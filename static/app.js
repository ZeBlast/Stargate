"use strict";

const $ = (s) => document.querySelector(s);
const state = {
  rot: new Map(),  // photos rotated in this session: file id -> when (fresh thumbnails, past the browser cache)
  coll: { favs: [], albums: [], keys: new Set() },  // favourites and albums
  info: null,
  share: null,
  path: "",
  entries: [],
  sort: localGet("sort") || "date",
  view: localGet("view") || "grid",
  groupDays: localGet("groupDays") === "1",  // headings by day in the grid, sorted by date
  selecting: false,
  selected: new Set(),
  media: [],
  vIndex: -1,
  blobCache: new Map(),
  shown: new Map(),
};
// The filter box above a folder: names that have every word typed,
// in this folder only (the Search page looks everywhere).
const ffind = { q: "", t: 0 };
// How far down each folder was scrolled (this tab, until it closes).
const folderScroll = new Map();
folderScroll.ready = null;
// One collator for name sorting. localeCompare with options builds a
// new one for every comparison: sorting 10,000 names took a third of a second.
const NAME_CMP = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" }).compare;
const NAME_CMP_CASE = new Intl.Collator(undefined, { numeric: true }).compare;
const prep = { t: 0, place: "" };  // "Preparing previews" (see prepStart)
// The last listings this tab saw, to draw a folder at once when it's opened again
const listCache = new Map();
function listKeep(place, data) {
  listCache.delete(place);
  listCache.set(place, { entries: data.entries.map((e) => ({ ...e })), limits: data.limits || [], ro: !!data.readonly, t: Date.now() });
  while (listCache.size > 12) listCache.delete(listCache.keys().next().value);
}

const ICONS = {
  cloud: '<svg viewBox="0 0 24 24"><path d="M7 18a4.5 4.5 0 01-.6-8.96A6 6 0 0118 8.5a4.75 4.75 0 01-.5 9.5z"/></svg>',
  storage: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/></svg>',
  gauge: '<svg viewBox="0 0 24 24"><path d="M12 14l4-4"/><path d="M3.3 17a9 9 0 1117.4 0"/></svg>',
  folder: '<svg class="dir-icon" viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><path d="M14.5 15.5a2.5 2.5 0 10-2.5-2.5" opacity=".7"/></svg>',  // with a ring segment
  file: '<svg viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z"/><path d="M14 3v5h5"/></svg>',
  computer: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>',
  upload: '<svg viewBox="0 0 24 24"><path d="M12 16V4M7 9l5-5 5 5M5 20h14"/></svg>',
  shield: '<svg viewBox="0 0 24 24"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/></svg>',
  inbox: '<svg viewBox="0 0 24 24"><path d="M4 13l2-8h12l2 8v6H4z"/><path d="M4 13h5l1 2h4l1-2h5"/></svg>',
  hub: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4M8 10h.01M11 10h5"/></svg>',
  caret: '<svg class="caret" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>',
  chev: '<svg class="go" viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg>',
  xfer: '<svg viewBox="0 0 24 24"><path d="M7 4v14M3 14l4 4 4-4M17 20V6M13 10l4-4 4 4"/></svg>',
  send: '<svg viewBox="0 0 24 24"><path d="M4 12l16-8-6 16-3-7z"/></svg>',
  link: '<svg viewBox="0 0 24 24"><path d="M10 14a4 4 0 005.7 0l3-3a4 4 0 00-5.7-5.7l-1 1M14 10a4 4 0 00-5.7 0l-3 3a4 4 0 005.7 5.7l1-1"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>',
  lock: '<svg class="lock" viewBox="0 0 24 24"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/></svg>',
  check: '<svg viewBox="0 0 24 24"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
  ext: '<svg viewBox="0 0 24 24"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/></svg>',
  timeline: '<svg viewBox="0 0 24 24"><path d="M6 3v18"/><circle cx="6" cy="7" r="2"/><circle cx="6" cy="16" r="2"/><path d="M10 7h10M10 16h7"/></svg>',
  x: '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  open: '<svg viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  save: '<svg viewBox="0 0 24 24"><path d="M12 3v12M7 10l5 5 5-5M5 21h14"/></svg>',
  share: '<svg viewBox="0 0 24 24"><path d="M12 15V3M7 8l5-5 5 5M5 13v6a2 2 0 002 2h10a2 2 0 002-2v-6"/></svg>',
  copyTo: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 00-2-2H5a2 2 0 00-2 2v9a2 2 0 002 2h3"/></svg>',
  moveTo: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><path d="M10 13h6M13.5 10.5L16 13l-2.5 2.5"/></svg>',
  cut: '<svg viewBox="0 0 24 24"><circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12"/></svg>',
  paste: '<svg viewBox="0 0 24 24"><rect x="8" y="2" width="8" height="4" rx="1"/><path d="M16 4h2a2 2 0 012 2v14a2 2 0 01-2 2H6a2 2 0 01-2-2V6a2 2 0 012-2h2"/></svg>',
  pencil: '<svg viewBox="0 0 24 24"><path d="M17 3a2.8 2.8 0 014 4L7.5 20.5 2 22l1.5-5.5z"/></svg>',
  info: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/></svg>',
  trash: '<svg viewBox="0 0 24 24"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6M10 11v6M14 11v6"/></svg>',
  folderPlus: '<svg viewBox="0 0 24 24"><path d="M3 7a2 2 0 012-2h4l2 2h8a2 2 0 012 2v8a2 2 0 01-2 2H5a2 2 0 01-2-2z"/><path d="M12 10.5v5M9.5 13h5"/></svg>',
  checkSq: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8.5 12l2.5 2.5 4.5-5"/></svg>',
  grid: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="7" height="7" rx="1"/><rect x="13" y="4" width="7" height="7" rx="1"/><rect x="4" y="13" width="7" height="7" rx="1"/><rect x="13" y="13" width="7" height="7" rx="1"/></svg>',
  list: '<svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h16"/></svg>',
  refresh: '<svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 10-2.3 5.7M20 4v7h-7"/></svg>',
  photo: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="M21 15l-5-5L5 21"/></svg>',
  video: '<svg viewBox="0 0 24 24"><rect x="2" y="6" width="14" height="12" rx="2"/><path d="M16 10l6-3v10l-6-3"/></svg>',
  audio: '<svg viewBox="0 0 24 24"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
  doc: '<svg viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/></svg>',
  sheet: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18"/></svg>',
  slides: '<svg viewBox="0 0 24 24"><rect x="2" y="3" width="20" height="14" rx="2"/><path d="M12 17v4M8 21h8"/></svg>',
  archive: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="5" rx="1"/><path d="M5 8v11a2 2 0 002 2h10a2 2 0 002-2V8M10 12h4"/></svg>',
  code: '<svg viewBox="0 0 24 24"><path d="M8 7l-5 5 5 5M16 7l5 5-5 5"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  big: '<svg viewBox="0 0 24 24"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>',
  dup: '<svg viewBox="0 0 24 24"><rect x="8" y="8" width="13" height="13" rx="2"/><path d="M4 16V5a1 1 0 011-1h11"/><path d="M12 14.5h5M14.5 12v5"/></svg>',
  plusCircle: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/></svg>',
  sort: '<svg viewBox="0 0 24 24"><path d="M7 15l5 5 5-5M7 9l5-5 5 5"/></svg>',
  sortDown: '<svg viewBox="0 0 24 24"><path d="M12 5v14M6 13l6 6 6-6"/></svg>',
  sortUp: '<svg viewBox="0 0 24 24"><path d="M12 19V5M6 11l6-6 6 6"/></svg>',
  undo: '<svg viewBox="0 0 24 24"><path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 010 11H11"/></svg>',
  plane: '<svg viewBox="0 0 24 24"><path d="M17.8 19.2L16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/></svg>',
  ok: '<svg class="ok" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/></svg>',
  bad: '<svg class="bad" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.5"/></svg>',
  note: '<svg class="info" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/></svg>',
  spin: '<svg class="spin gate-spin" viewBox="0 0 24 24"><circle class="gs-ring" cx="12" cy="12" r="8.6"/><path class="gs-sweep" d="M12 6.4a5.6 5.6 0 0 1 5.6 5.6"/><path class="gs-c gs-c1" d="M10.2 1.6L12 4l1.8-2.4"/><path class="gs-c gs-c2" d="M10.2 1.6L12 4l1.8-2.4" transform="rotate(120 12 12)"/><path class="gs-c gs-c3" d="M10.2 1.6L12 4l1.8-2.4" transform="rotate(240 12 12)"/></svg>',  // a tiny gate dialing
  command: '<svg viewBox="0 0 24 24"><path d="M9 6a3 3 0 10-3 3h12a3 3 0 10-3-3v12a3 3 0 103-3H6a3 3 0 103 3z"/></svg>',
  sun: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  logout: '<svg viewBox="0 0 24 24"><path d="M15 4h3a2 2 0 012 2v12a2 2 0 01-2 2h-3M10 17l-5-5 5-5M5 12h11"/></svg>',
  drive: '<svg viewBox="0 0 24 24"><rect x="4" y="6" width="16" height="13" rx="3"/><path d="M4 10h16M8 14.5h.01M11 14.5h5M9 6V4h6v2"/></svg>',  // a cargo pod
  usb: '<svg viewBox="0 0 24 24"><rect x="6" y="9" width="12" height="12" rx="2"/><path d="M9 9V3h6v6M10.5 6h.01M13.5 6h.01M9 15h6"/></svg>',
  flow: '<svg viewBox="0 0 24 24"><circle cx="5" cy="6" r="2"/><circle cx="19" cy="18" r="2"/><path d="M7 6h6a4 4 0 014 4v6"/><path d="M14 13l3 3 3-3"/></svg>',
  eject: '<svg viewBox="0 0 24 24"><path d="M12 5l7 8H5z"/><path d="M5 18h14"/></svg>',
  phone: '<svg viewBox="0 0 24 24"><rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/></svg>',
  sidebar: '<svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>',
  star: '<svg viewBox="0 0 24 24"><path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z"/></svg>',
  album: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="14" height="14" rx="2"/><path d="M7 3h12a2 2 0 012 2v12M3 15l4-4 4 4 2-2 4 4"/></svg>',
  guest: '<svg viewBox="0 0 24 24"><circle cx="9" cy="8" r="3.5"/><path d="M3 20a6 6 0 0112 0M16 4.5a3.5 3.5 0 010 7M18 14a6 6 0 013 6"/></svg>',
  pulse: '<svg viewBox="0 0 24 24"><path d="M3 12h4l3-7 4 14 3-7h4"/></svg>',
  pin: '<svg viewBox="0 0 24 24"><path d="M9 4h6l-1 6 3 3v2H7v-2l3-3zM12 15v6"/></svg>',
  eye: '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
};
const KIND_ICON = { photo: "photo", video: "video", audio: "audio", pdf: "doc", doc: "doc", sheet: "sheet", slides: "slides", archive: "archive", code: "code", folder: "folder", other: "file" };
const KIND_LABEL = { photo: "Photos", video: "Videos", audio: "Audio", doc: "Documents", pdf: "PDFs", sheet: "Spreadsheets", slides: "Presentations", archive: "Archives", code: "Code and text", folder: "Folders", other: "Other files" };
const IS_MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const MOD = IS_MAC ? "⌘" : "Ctrl ";
document.querySelectorAll(".modkey").forEach((k) => { k.textContent = MOD + "K"; });

function localGet(k) { try { return localStorage.getItem("fh." + k); } catch { return null; } }
function localSet(k, v) {
  try { localStorage.setItem("fh." + k, v); } catch {}
  if (k === "view" || k === "sort") { try { tabKeep(k, v); } catch { /* tabs not set up yet */ } }  // each tab keeps its own
}
function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function joinPath(a, b) { return [a, b].filter(Boolean).join("/"); }
// Files are fetched by a random id from the hub, never by folder or file name,
// so names don't end up in browser history, download lists or synced browser data.
function fileUrl(entry) { return "/f/" + entry.id; }
function thumbUrl(entry) { return (state.info.thumbs ? "/t/" : "/f/") + entry.id + (state.rot.has(entry.id) ? "?r=" + state.rot.get(entry.id) : ""); }
function cleanUrl(entry, download) { return "/f/" + entry.id + "?clean=1" + (download ? "&dl=1" : ""); }

function fmtSize(n) {
  if (n < 1024) return n + " B";
  const u = ["KB", "MB", "GB", "TB"]; let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < u.length - 1);
  return n.toFixed(n < 10 ? 1 : 0) + " " + u[i];
}
function fmtDate(t) { return new Date(t * 1000).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }); }
function fmtStamp(t) { return new Date(t * 1000).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }); }

/* ------------------------------------------------------------ toasts */

// Stacked notifications in the corner, like shadcn's Sonner: the newest in
// front, older ones peeking behind it; hover to fan them out. Each can carry
// a short description and one action (Undo, Open…). Returns a handle so a
// "working…" toast can be updated or closed when the work is done.
const toasts = [];
function toast(msg, ms = 4000, opts = {}) {
  if (!msg) return;  // e.g. the PIN prompt was cancelled
  if (typeof ms === "object") { opts = ms; ms = opts.ms || 4000; }
  const el = document.createElement("div");
  el.className = "toast enter";
  el.setAttribute("role", opts.type === "error" ? "alert" : "status");
  const t = { el, timer: null, closed: false };
  t.update = (m, o = {}) => {
    const type = o.type || opts.type;
    t.loading = type === "loading";
    const icon = { success: ICONS.ok, error: ICONS.bad, info: ICONS.note, loading: ICONS.spin }[type] || "";
    el.classList.toggle("no-icon", !icon);
    el.innerHTML = `${icon}<div class="t-body"><div class="t-title">${esc(m)}</div>${o.desc || opts.desc ? `<div class="t-desc">${esc(o.desc || opts.desc)}</div>` : ""}</div>` +
      (opts.action && !o.noAction ? `<button class="t-act">${esc(opts.action.label)}</button>` : "");
    const b = el.querySelector(".t-act");
    if (b) b.addEventListener("click", () => { t.close(); opts.action.fn(); });
    if (o.ms !== undefined) t.arm(o.ms);
    layoutToasts();
    return t;
  };
  t.arm = (d) => { clearTimeout(t.timer); if (d) t.timer = setTimeout(() => t.close(), d); };
  t.close = () => {
    if (t.closed) return;
    t.closed = true; clearTimeout(t.timer);
    el.classList.add("leave");
    toasts.splice(toasts.indexOf(t), 1);
    layoutToasts();
    setTimeout(() => el.remove(), 300);
  };
  t.update(msg);
  $("#toaster").appendChild(el);
  toasts.push(t);
  while (toasts.filter((x) => !x.closed).length > 4) toasts[0].close();
  requestAnimationFrame(() => { el.classList.remove("enter"); layoutToasts(); });
  t.arm(opts.type === "loading" ? 0 : ms);
  return t;
}
// Toasts always stack one above the other, each at its own
// height, so they never overlap. The newest is at the bottom. If they
// would run off the top of the window, the oldest ones close early.
function layoutToasts() {
  const room = Math.max(120, innerHeight - 140);
  let y = 0;
  [...toasts].reverse().forEach((t, i) => {
    const h = t.el.offsetHeight || 56;
    if (i > 0 && y + h > room && !t.closed) { setTimeout(() => t.close(), 0); return; }
    t.el.style.zIndex = String(100 - i);
    t.el.style.opacity = "";
    t.el.style.transform = `translateY(${-y}px)`;
    y += h + 10;
  });
}
window.addEventListener("resize", () => layoutToasts());
$("#toaster").addEventListener("mouseenter", () => { layoutToasts(); toasts.forEach((t) => clearTimeout(t.timer)); });
$("#toaster").addEventListener("mouseleave", () => { layoutToasts(); toasts.forEach((t) => t.loading || t.arm(3000)); });

/* ------------------------------------------------------------ dialogs */

// Confirm and "type a name" dialogs in the page's own style (shadcn
// AlertDialog). They resolve to true/false or the typed text (null = cancel).
let dlgResolve = null;
function openDialog({ title, text = "", ok = "OK", danger = false, input = null, select = null, password = false }) {
  if (dlgResolve) dlgResolve(input !== null ? null : false);
  $("#dlgTitle").textContent = title;
  $("#dlgText").textContent = text;
  $("#dlgText").hidden = !text;
  const inp = $("#dlgInput");
  inp.hidden = input === null;
  inp.type = password ? "password" : "text";
  inp.autocomplete = password ? "current-password" : "off";
  inp.value = input || "";
  $("#dlgOk").textContent = ok;
  $("#dlgOk").className = "btn " + (danger ? "danger-solid" : "primary");
  $("#dialog").hidden = false;
  setTimeout(() => {
    if (input !== null) { inp.focus(); inp.setSelectionRange(0, select != null ? select : inp.value.length); }
    else $(danger ? "#dlgCancel" : "#dlgOk").focus();
  }, 30);
  return new Promise((res) => { dlgResolve = (v) => { dlgResolve = null; $("#dialog").hidden = true; res(v); }; });
}
function confirmDialog(title, text, ok = "Continue", danger = false) { return openDialog({ title, text, ok, danger }); }
function promptDialog(title, value = "", ok = "Save", text = "", select = null) { return openDialog({ title, text, ok, input: value, select }); }
$("#dlgForm").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!dlgResolve) return;
  if (!$("#dlgInput").hidden) { const v = $("#dlgInput").value.trim(); if (!v) return $("#dlgInput").focus(); dlgResolve(v); }
  else dlgResolve(true);
});
$("#dlgCancel").addEventListener("click", () => dlgResolve && dlgResolve($("#dlgInput").hidden ? false : null));
$("#dialog").addEventListener("click", (e) => { if (e.target.id === "dialog" && dlgResolve) dlgResolve($("#dlgInput").hidden ? false : null); });
/* One rule for every layer. The dialog, a sheet, the
   viewer, the command palette, the menu and the right-click menu each keep
   track of what opened them; Escape closes only the one on top; focus stays
   inside a modal one while it's open (Tab and Shift+Tab wrap around) and goes
   back to what opened it when it closes. */
const LAYERS = [];
const LAYER_CLOSE = {
  dialog: () => dlgResolve && dlgResolve($("#dlgInput").hidden ? false : null),
  sheet: () => closeSheet(),
  viewer: () => closeViewer(),
  cmdk: () => closeCmdk(),
  menu: () => { $("#menu").hidden = true; },
  ctx: () => closeCtx(),
};
const MODAL = new Set(["dialog", "sheet", "viewer", "cmdk"]);
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"]), video[controls], audio[controls]';
function focusables(el) { return [...el.querySelectorAll(FOCUSABLE)].filter((x) => !x.closest("[hidden]") && x.getClientRects().length); }
function topLayer() { return LAYERS[LAYERS.length - 1] || null; }
function layerChanged(id) {
  const el = document.getElementById(id), open = !el.hidden, i = LAYERS.findIndex((l) => l.id === id);
  if (open && i < 0) {
    const a = document.activeElement;
    LAYERS.push({ id, el, opener: a && a !== document.body && !el.contains(a) ? a : null });
    if (MODAL.has(id)) setTimeout(() => { if (!el.hidden && !el.contains(document.activeElement)) { const f = focusables(el); (f.find((x) => x.matches("[autofocus], input, textarea")) || f[0] || el).focus({ preventScroll: true }); } }, 40);
  } else if (!open && i >= 0) {
    const [l] = LAYERS.splice(i, 1);
    const back = l.opener;
    // Give focus back, unless it already moved somewhere on purpose (another layer, a new page).
    setTimeout(() => {
      const a = document.activeElement;
      if (a && a !== document.body && a.isConnected && !l.el.contains(a)) return;
      const top = topLayer();
      // The item that was open, if the list was drawn again meanwhile.
      const k = state.focusKey || state.cur;
      const again = !top && k && $("#main").querySelector(`[data-key="${CSS.escape(k)}"]`);
      if (back && back.isConnected && back.getClientRects().length && (!top || top.el.contains(back)) && !(again && back.closest("#side"))) back.focus({ preventScroll: true });
      else if (again) again.focus({ preventScroll: true });
      else if (top) { const f = focusables(top.el); if (f[0]) f[0].focus({ preventScroll: true }); }
      else focusPage();
    }, 0);
  }
}
for (const id of Object.keys(LAYER_CLOSE)) {
  const el = document.getElementById(id);
  if (el) new MutationObserver(() => layerChanged(id)).observe(el, { attributes: true, attributeFilter: ["hidden"] });
}
addEventListener("keydown", (e) => {
  const top = topLayer();
  if (!top) return;
  if (e.key === "Escape") {
    // The text editor asks about unsaved changes itself.
    if (top.id === "viewer" && e.target.closest && e.target.closest(".v-edit, textarea")) return;
    e.preventDefault(); e.stopImmediatePropagation();
    LAYER_CLOSE[top.id]();
    return;
  }
  if (e.key === "Tab" && MODAL.has(top.id)) {
    const f = focusables(top.el);
    if (!f.length) { e.preventDefault(); return; }
    const i = f.indexOf(document.activeElement);
    if (e.shiftKey && (i <= 0)) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && (i === f.length - 1 || i < 0)) { e.preventDefault(); f[0].focus(); }
  }
}, true);
document.addEventListener("focusin", (e) => {
  const top = topLayer();
  if (!top || !MODAL.has(top.id) || top.el.contains(e.target) || e.target.closest("#toaster")) return;
  const f = focusables(top.el);
  (f[0] || top.el).focus({ preventScroll: true });
});
// After a new page arrives (or a layer closes with nothing to go back to),
// put focus at the top of the page, not nowhere: a keyboard user carries on
// from the page's heading instead of from the start of the document.
function focusPage() {
  if (topLayer() || state.focusKey) return;
  const a = document.activeElement;
  if (a && a !== document.body && a.isConnected && a.getClientRects().length) return;
  const t = $("#main").querySelector("h1, h2, [data-key]");
  if (!t) return;
  if (!t.matches("[data-key], a, button") && !t.hasAttribute("tabindex")) t.tabIndex = -1;
  t.focus({ preventScroll: true });
}
function anyModal() { return !$("#viewer").hidden || !$("#sheet").hidden || !$("#dialog").hidden || !$("#cmdk").hidden; }

async function api(path, opts = {}, retried = false) {
  const headers = { ...(opts.headers || {}) };
  if (opts.method && opts.method !== "GET") headers["X-Stargate"] = "1";
  const res = await fetch(path, { credentials: "same-origin", ...opts, headers });
  if (res.status === 401) { showLogin(); throw new Error("Please log in"); }
  const data = await res.json().catch(() => ({}));
  if (res.status === 403 && data.stepup && !retried && !opts.noStepup) {
    // Owner-only action: type the PIN again (good for 5 minutes on this device), then carry on.
    if (await stepUp()) return api(path, opts, true);
    const err = new Error(""); err.status = 403; err.cancelled = true; throw err;  // toast() skips an empty message
  }
  if (!res.ok) { const err = new Error(data.error || res.statusText); err.status = res.status; err.data = data; throw err; }
  return data;
}

async function stepUp() {
  let note = "Adding or removing devices, linking computers, drive passwords, releasing held files and Google sign-in need your PIN again. You won't be asked again for 5 minutes.";
  for (;;) {
    const pin = await openDialog({ title: "Type your PIN", text: note, ok: "Confirm", input: "", password: true });
    if (pin === null) return false;
    try {
      await api("/api/stepup", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin }) }, true);
      return true;
    } catch (err) { note = err.message === "Wrong PIN" ? "That PIN is wrong. Try again." : err.message; }
  }
}

/* ------------------------------------------------------------ login */

function showLogin() {
  if (typeof liveClose === "function") liveClose();
  $("#app").hidden = true;
  $("#viewer").hidden = true;
  $("#login").hidden = false;
  setTimeout(() => $("#pin").focus(), 50);
}

$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#loginError").textContent = "";
  try {
    const pin = $("#pin").value.trim();
    const r = state.pairTok ? await api("/api/pair/redeem", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: state.pairTok, pin }) })
      : await api("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin }) });
    state.pairTok = null;
    // Logging in is dialling the gate: the slots settle, "GATE OPEN"
    $("#pinSlots").classList.add("open");
    $("#gateOpen").hidden = false; $("#gateOpen").textContent = "GATE OPEN";
    await new Promise((ok) => setTimeout(ok, matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 520));
    signInToast(r && r.device);
    $("#pin").value = ""; pinSlots();
    $("#pinSlots").classList.remove("open"); $("#gateOpen").hidden = true;
    start();
  } catch (err) {
    $("#loginError").textContent = err.message;
    const sl = $("#pinSlots"); sl.classList.remove("pin-shake"); void sl.offsetWidth; sl.classList.add("pin-shake");
  }
});
// six chevron slots light and lift as each digit lands
function pinSlots() {
  const n = $("#pin").value.length, sl = $("#pinSlots");
  sl.querySelectorAll("i").forEach((el, i) => el.classList.toggle("lit", i < n));
  sl.classList.toggle("more", n > 6);
}
$("#pin").addEventListener("input", pinSlots);
// A PIN can have letters and symbols too. A phone shows the number
// pad for the PIN (most are digits); this switches to the full keyboard,
// and the choice is remembered on this device.
function pinKeyboard(full) {
  const inp = $("#pin"), b = $("#pinKbd");
  inp.inputMode = full ? "text" : "numeric";
  b.setAttribute("aria-pressed", String(full));
  b.innerHTML = full ? "Only numbers? <b>123</b>" : "Letters or symbols in your PIN? <b>ABC</b>";
}
pinKeyboard(localGet("pinKbd") === "text");
$("#pinKbd").addEventListener("click", () => {
  const full = $("#pin").inputMode !== "text";
  pinKeyboard(full);
  localSet("pinKbd", full ? "text" : "numeric");
  const inp = $("#pin"); inp.blur(); setTimeout(() => inp.focus(), 60);  // the phone shows the other keyboard
});

/* ------------------------------------------------------------ routing */

// The folder you're in is kept in the tab's own history state, not in the
// address. The address bar only ever shows "#/browse".
function parseHash() {
  const h = location.hash.replace(/^#\/?/, "");
  if (h === "pc") { history.replaceState({ share: "@pc", path: "" }, "", "#/browse"); return { share: "@pc", path: "" }; }
  if (["setup", "certificate", "devices", "add-device", "drive", "landing", "transfers", "storage", "cloud", "trash", "activity", "favourites", "albums", "pipelines", "drives", "computer", "portals", "health", "timeline", "share"].includes(h)) return { page: h, share: null, path: "" };
  const st = history.state || {};
  if (h === "album" && st.album) return { page: "album", album: st.album, share: null, path: "" };
  if (h === "search") return { page: "search", share: null, path: "" };
  if (h === "browse" && st.share) return { share: st.share, path: st.path || "" };
  return { share: null, path: "" };
}
function go(share, path = "") {
  if (share) history.pushState({ share, path }, "", "#/browse");
  else history.pushState({}, "", "#/");
  render();
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("[data-go]");
  if (!a) return;
  e.preventDefault();
  go(a.dataset.go === "home" ? null : a.dataset.share, a.dataset.path || "");
});

let lastNav = "";
function onNav() {
  if (!$("#viewer").hidden) {
    if (!(history.state && history.state.viewer)) closeViewer(true);
    return;
  }
  const key = location.hash + JSON.stringify(history.state);
  // The step back that closing the viewer took. history.back() lands
  // later than closeViewer returns, so lastNav can't know it yet; the folder
  // underneath is already on screen, untouched: don't draw it (or ask for it) again.
  if (state.expectPop && Date.now() - state.expectPop < 2000 && !(history.state && history.state.viewer)) {
    state.expectPop = 0; lastNav = key;
    setTimeout(() => { history.scrollRestoration = "auto"; }, 300);  // after the browser's own restore step
    return;
  }
  if (state.expectPop) history.scrollRestoration = "auto";
  state.expectPop = 0;
  if (key === lastNav) return;  // popstate and hashchange can both fire for one step
  render();
}
window.addEventListener("hashchange", onNav);
window.addEventListener("popstate", onNav);

/* ------------------------------------------------------------ Tabs */

// Tabs, like File Explorer's: each keeps its own place (a folder on any
// device, or a page such as Storage) and its own view and sort. The page
// itself still shows one place at a time; switching a tab goes there. Tabs
// are remembered in this browser only. Drop files on a tab to move or copy
// them into its folder; hold them over a tab for a moment to switch to it.
// On a phone the bar folds into one button that opens a list.
const TABS_MAX = 12;
const tabs = (() => {
  let t = null;
  try { t = JSON.parse(localGet("tabs") || "null"); } catch { t = null; }
  if (!t || !Array.isArray(t.list) || !t.list.length) t = { list: [{ id: 1, share: null, path: "", page: "" }], active: 1, seq: 1 };
  t.list = t.list.filter((x) => x && typeof x.id === "number").slice(0, TABS_MAX);
  if (!t.list.length) t.list = [{ id: 1, share: null, path: "", page: "" }];
  if (!t.list.some((x) => x.id === t.active)) t.active = t.list[0].id;
  t.seq = Math.max(t.seq || 1, ...t.list.map((x) => x.id));
  return t;
})();
function tabsSave() { try { localStorage.setItem("fh.tabs", JSON.stringify(tabs)); } catch {} }
function activeTab() { return tabs.list.find((x) => x.id === tabs.active) || tabs.list[0]; }
function tabKeep(k, v) { const t = activeTab(); if (t) { t[k] = v; tabsSave(); } }
function tabTitle(t) {
  if (t.page) return t.page === "album" ? "Album" : String(PAGE_TITLES[t.page] || t.page).replace(/<[^>]*>/g, "");
  if (!t.share) return N("home");
  if (t.path) return t.path.split("/").pop();
  return folderName(t.share);
}
function tabWhere(t) {
  if (t.page || !t.share) return "";
  if (t.share === "@inbox") return "Inbox";
  const d = state.info ? deviceOf(t.share) : null;
  return d ? d.name : "";
}
function tabIcon(t) {
  if (!t.share && !t.page) return ICONS.hub;
  if (t.page) return ICONS[{ storage: "storage", devices: "link", transfers: "xfer", trash: "trash", search: "search", portals: "paste", favourites: "star", albums: "album", album: "album", activity: "clock", landing: "shield", pipelines: "flow", drives: "usb", cloud: "cloud", computer: "hub", health: "pulse" }[t.page] || "file"];
  if (t.share === "@pc") return ICONS.computer;
  return ICONS.folder;
}
// Called on every render: the active tab follows wherever you go.
function tabsSync() {
  const { share, path, page, album } = parseHash(), t = activeTab();
  t.share = share || null; t.path = path || ""; t.page = page || ""; t.album = album || null;
  if (!t.view) t.view = state.view;
  if (!t.sort) t.sort = state.sort;
  tabsSave();
  paintTabs();
}
function tabGo(t) {
  if (t.view) state.view = t.view;
  if (t.sort) state.sort = t.sort;
  if (t.page === "album" && t.album) history.pushState({ album: t.album }, "", "#/album");
  else if (t.page) history.pushState({}, "", "#/" + t.page);
  else if (t.share) history.pushState({ share: t.share, path: t.path || "" }, "", "#/browse");
  else history.pushState({}, "", "#/");
  render();
}
function switchTab(id) {
  if (id === tabs.active) return;
  const t = tabs.list.find((x) => x.id === id);
  if (!t) return;
  tabs.active = id; tabsSave();
  if (!$("#viewer").hidden) closeViewer();
  tabGo(t);
}
function newTab(share = null, path = "", opts = {}) {
  if (tabs.list.length >= TABS_MAX) return toast(`That's ${TABS_MAX} tabs. Close one first.`);
  const cur = activeTab();
  const t = { id: ++tabs.seq, share, path, page: opts.page || "", view: (cur && cur.view) || state.view, sort: (cur && cur.sort) || state.sort };
  const at = tabs.list.indexOf(cur);
  tabs.list.splice(at + 1, 0, t);
  if (opts.background) { tabsSave(); paintTabs(); toast(`Opened “${tabTitle(t)}” in a new tab`, 1600); return; }
  tabs.active = t.id; tabsSave();
  tabGo(t);
}
function closeTab(id) {
  const i = tabs.list.findIndex((x) => x.id === id);
  if (i < 0) return;
  if (tabs.list.length === 1) { const t = tabs.list[0]; t.share = null; t.path = ""; t.page = ""; tabsSave(); return tabGo(t); }
  tabs.list.splice(i, 1);
  if (tabs.active === id) { tabs.active = tabs.list[Math.min(i, tabs.list.length - 1)].id; tabsSave(); tabGo(activeTab()); }
  else { tabsSave(); paintTabs(); }
}
function paintTabs() {
  const bar = $("#ftabs");
  if (!bar) return;
  const html = tabs.list.map((t, i) => {
    const on = t.id === tabs.active, where = tabWhere(t), drop = t.share && !t.page ? ` data-drop-share="${esc(t.share)}" data-drop-path="${esc(t.path || "")}"` : "";
    return `<div class="ftab${on ? " on" : ""}" role="tab" aria-selected="${on}" tabindex="${on ? 0 : -1}" draggable="true" data-tab="${t.id}"${drop}
      title="${esc(tabTitle(t))}${where ? " · on " + esc(where) : ""}${i < 9 ? ` (Alt+${i + 1})` : ""}">${tabIcon(t)}<span class="ftab-t">${esc(tabTitle(t))}</span>${where ? `<small class="ftab-d">${esc(where)}</small>` : ""}
      <button type="button" class="ftab-x" data-tab-close="${t.id}" tabindex="-1" aria-label="Close tab ${esc(tabTitle(t))}">${ICONS.x}</button></div>`;
  }).join("") + `<button type="button" class="ftab-new" data-tab-new aria-label="New tab" data-tip="New tab">${ICONS.plus}</button>`;
  if (bar._html !== html) {
    const focused = bar.contains(document.activeElement);
    bar.innerHTML = html; bar._html = html;
    if (focused) { const a = bar.querySelector(".ftab.on"); if (a) a.focus({ preventScroll: true }); }
    const a = bar.querySelector(".ftab.on"); if (a) a.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  bar.classList.toggle("single", tabs.list.length < 2);
  const sw = $("#tabSwitch");
  if (sw) { sw.hidden = tabs.list.length < 2; sw.querySelector("b").textContent = String(tabs.list.length); sw.setAttribute("aria-label", `${tabs.list.length} tabs: show them`); }
}
document.addEventListener("click", (e) => {
  const x = e.target.closest("[data-tab-close]");
  if (x) { e.stopPropagation(); return closeTab(Number(x.dataset.tabClose)); }
  if (e.target.closest("[data-tab-new]")) { closeSheet(); return newTab(); }
  const t = e.target.closest("[data-tab]");
  if (t) { if (t.closest("#sheet")) closeSheet(); return switchTab(Number(t.dataset.tab)); }
  if (e.target.closest("#tabSwitch")) return openTabSheet();
});
// middle-click: on a tab closes it; on a folder opens it in a new tab (as does Ctrl/⌘-click)
document.addEventListener("auxclick", (e) => {
  if (e.button !== 1) return;
  const t = e.target.closest("[data-tab]");
  if (t) { e.preventDefault(); return closeTab(Number(t.dataset.tab)); }
  const f = folderUnder(e.target);
  if (f) { e.preventDefault(); newTab(f.share, f.path, { background: true }); }
});
document.addEventListener("mousedown", (e) => { if (e.button === 1 && (e.target.closest("[data-tab]") || folderUnder(e.target))) e.preventDefault(); });  // no autoscroll
document.addEventListener("click", (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.button !== 0) return;
  const f = folderUnder(e.target);
  if (!f || !e.target.closest("[data-go], #side, #crumbs")) return;
  e.preventDefault(); e.stopImmediatePropagation();
  newTab(f.share, f.path, { background: true });
}, true);
function folderUnder(el) {
  const g = el.closest && el.closest("[data-go='folder']");
  if (g) return { share: g.dataset.share, path: g.dataset.path || "" };
  const it = el.closest && el.closest("#main [data-key]");
  if (it) { const f = shown(it.dataset.key); if (f && f.dir) return { share: f.share, path: f.rel }; }
  return null;
}
// keyboard: Alt+1…9 picks a tab; arrows move along the bar; Delete closes
document.addEventListener("keydown", (e) => {
  if (e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[1-9]$/.test(e.code) && !anyModal()) {
    const t = tabs.list[Number(e.code.slice(5)) - 1];
    if (t) { e.preventDefault(); switchTab(t.id); }
    return;
  }
  const cur = e.target.closest && e.target.closest("#ftabs [data-tab]");
  if (!cur) return;
  const i = tabs.list.findIndex((x) => x.id === Number(cur.dataset.tab));
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
    e.preventDefault();
    const n = tabs.list[(i + (e.key === "ArrowRight" ? 1 : -1) + tabs.list.length) % tabs.list.length];
    switchTab(n.id);
  } else if (e.key === "Delete") { e.preventDefault(); closeTab(Number(cur.dataset.tab)); }
});
// reorder by dragging a tab along the bar (its own drag type, so it never counts as a file)
const TAB_DND = "application/x-stargate-tab";
document.addEventListener("dragstart", (e) => {
  const t = e.target.closest && e.target.closest("#ftabs [data-tab]");
  if (!t) return;
  e.dataTransfer.setData(TAB_DND, t.dataset.tab);
  e.dataTransfer.effectAllowed = "move";
});
let tabHover = null;
document.addEventListener("dragover", (e) => {
  const t = e.target.closest && e.target.closest("#ftabs [data-tab]");
  if (e.dataTransfer.types.includes(TAB_DND)) {
    if (!t) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "move";
    document.querySelectorAll(".ftab.drop-before, .ftab.drop-after").forEach((x) => x.classList.remove("drop-before", "drop-after"));
    const r = t.getBoundingClientRect();
    t.classList.add(e.clientX < r.left + r.width / 2 ? "drop-before" : "drop-after");
    return;
  }
  // files held over a tab for a moment: switch to it, so they can go into a sub-folder there
  if (t && Number(t.dataset.tab) !== tabs.active) {
    if (!tabHover || tabHover.id !== t.dataset.tab) {
      clearTimeout(tabHover && tabHover.timer);
      tabHover = { id: t.dataset.tab, timer: setTimeout(() => { tabHover = null; switchTab(Number(t.dataset.tab)); }, 800) };
    }
  } else if (tabHover && (!t || t.dataset.tab !== tabHover.id)) { clearTimeout(tabHover.timer); tabHover = null; }
});
document.addEventListener("drop", (e) => {
  if (tabHover) { clearTimeout(tabHover.timer); tabHover = null; }
  if (!e.dataTransfer.types.includes(TAB_DND)) return;
  const t = e.target.closest && e.target.closest("#ftabs [data-tab]");
  document.querySelectorAll(".ftab.drop-before, .ftab.drop-after").forEach((x) => x.classList.remove("drop-before", "drop-after"));
  if (!t) return;
  e.preventDefault();
  const from = tabs.list.findIndex((x) => x.id === Number(e.dataTransfer.getData(TAB_DND)));
  if (from < 0) return;
  const [m] = tabs.list.splice(from, 1);
  let to = tabs.list.findIndex((x) => x.id === Number(t.dataset.tab));
  if (to < 0) to = tabs.list.length; else if (t.classList.contains("drop-after") || e.clientX > t.getBoundingClientRect().left + t.getBoundingClientRect().width / 2) to++;
  tabs.list.splice(to, 0, m);
  tabsSave(); paintTabs();
});
document.addEventListener("dragend", () => { document.querySelectorAll(".ftab.drop-before, .ftab.drop-after").forEach((x) => x.classList.remove("drop-before", "drop-after")); if (tabHover) { clearTimeout(tabHover.timer); tabHover = null; } });
// phone: the list of tabs in a drawer
function openTabSheet() {
  const body = openSheet(`${tabs.list.length} tabs`, `<p class="placard">TABS · ${tabs.list.length} OPEN</p><div class="tab-list" role="tablist">${tabs.list.map((t) => {
    const on = t.id === tabs.active, where = tabWhere(t);
    return `<div class="tab-li${on ? " on" : ""}"><button type="button" class="tab-go" data-tab="${t.id}" role="tab" aria-selected="${on}">${tabIcon(t)}<span><b>${esc(tabTitle(t))}</b>${where ? `<small>${esc(where)}</small>` : ""}</span></button>
      <button type="button" class="icon-btn" data-tab-close="${t.id}" aria-label="Close tab ${esc(tabTitle(t))}">${ICONS.x}</button></div>`;
  }).join("")}</div><p class="sheet-actions"><button type="button" class="btn primary" data-tab-new>${ICONS.plus}New tab</button></p>`);
  body.addEventListener("click", (e) => { if (e.target.closest("[data-tab-close]") && tabs.list.length > 0) setTimeout(() => { if (!$("#sheet").hidden) openTabSheet(); }, 0); });
}

async function start() {
  state.me = await fetch("/api/me").then((r) => r.json()).catch(() => state.me || {});
  if (needsCert(state.me)) {
    // Paired, but this device must install its certificate before it can do anything else.
    history.replaceState(null, "", "#/certificate");
    $("#login").hidden = true;
    $("#app").hidden = false;
    $("#toolbar").hidden = true; $("#uploadFab").hidden = true; $("#backBtn").hidden = true;
    return renderCertificate();
  }
  try {
    state.info = await api("/api/shares");
  } catch { return; }
  if (location.hash.startsWith("#/pair/")) history.replaceState(null, "", "#/");
  loadCollections();
  pollShares();
  document.title = "Stargate";
  $("#login").hidden = true;
  if ($("#app").hidden) { $("#app").classList.add("app-in"); setTimeout(() => $("#app").classList.remove("app-in"), 400); }
  $("#app").hidden = false;
  render();
}

// A tiny offline page for when the hub can't be reached.
// The worker keeps only that page; see static/sw.js. Needs a trusted certificate.
if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

async function boot() {
  const me = await fetch("/api/me").then((r) => r.json()).catch(() => ({}));
  state.me = me;
  $("#loginTitle").textContent = "Stargate";
  const moved = location.hash.match(/^#\/moved\/([\w-]+)/);
  if (moved) {
    // Sent on from the old hub's address after a hub switch: sign in here as the same device.
    history.replaceState(null, "", "#/");
    if (!me.authed) {
      try {
        await api("/api/moved/redeem", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: moved[1] }) });
        toast("The hub moved here", { type: "success", desc: "You're signed in as before. Bookmark or re-add this page to your home screen." });
        return start();
      } catch (err) { showLogin(); $("#loginError").textContent = err.message; return; }
    }
  }
  const pair = location.hash.match(/^#\/pair\/([\w-]+)(?:\/([\w-]+))?/);
  if (pair) {
    // keep the one-time code out of history; "#/pair/CODE/page" opens that page after pairing
    history.replaceState(null, "", pair[2] ? "#/" + pair[2] : "#/");
    if (!me.authed) {
      try {
        const r = await api("/api/pair/redeem", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: pair[1] }) });
        signInToast(r.device);
        return start();
      } catch (err) {
        showLogin();
        if (err.data && err.data.pin) {
          // This pairing link came from a linked computer: it also takes the PIN.
          state.pairTok = pair[1];
          $("#loginError").textContent = "Type your PIN to finish pairing this browser.";
        } else $("#loginError").textContent = err.message;
        return;
      }
    }
  }
  if (location.hash === "#/setup" && !me.authed) { $("#login").hidden = true; $("#app").hidden = false; return renderSetup(); }
  if (me.authed) start(); else showLogin();
}

/* ------------------------------------------------------------ render */

// Page changes: the new page fades and rises in over 160 ms
// once its content is there, and a loading skeleton only appears if the page
// takes longer than 120 ms (on a home network most folders are faster, and a
// skeleton that flashes reads as flicker). Reduced motion turns the motion off
// with every other animation.
const pageNav = { route: null, pending: false, holdTimer: 0, dir: 0 };
function pageEnter() {
  const m = $("#main");
  m.classList.remove("page-in", "page-fwd", "page-back");
  void m.offsetWidth;  // restart the animation
  m.classList.add("page-in");
  // Into a folder the page comes in from the right, back out of one from the left
  if (pageNav.dir) m.classList.add(pageNav.dir > 0 ? "page-fwd" : "page-back");
}
new MutationObserver(() => {
  if (!pageNav.pending) return;
  const m = $("#main");
  if (!m.firstElementChild || m.querySelector(".skel, .grid > .tile:empty")) return;  // still a placeholder
  pageNav.pending = false;
  pageEnter();
  setTimeout(focusPage, 0);
}).observe($("#main"), { childList: true });
$("#main").addEventListener("animationend", (e) => { if (e.target === e.currentTarget) e.currentTarget.classList.remove("page-in"); });
// Deeper in the same folder tree (or from Home into a folder) is forward, the reverse
// is back; anything else (another page, a sideways jump) just fades.
function routeDir(a, b) {
  let x, y;
  try { x = JSON.parse(a); y = JSON.parse(b); } catch { return 0; }
  const [s1, p1, g1, al1] = x, [s2, p2, g2, al2] = y;
  if (g1 || g2 || al1 || al2) return 0;
  if (!s1 && s2) return 1;
  if (s1 && !s2) return -1;
  if (s1 !== s2) return 0;
  const under = (p, q) => (q || "") !== (p || "") && (!p || (q || "").startsWith(p + "/"));
  return under(p1, p2) ? 1 : under(p2, p1) ? -1 : 0;
}
function routeChanged(key) {
  if (key === pageNav.route) return false;
  const first = pageNav.route === null;
  pageNav.dir = first ? 0 : routeDir(pageNav.route, key);
  pageNav.route = key;
  if (first) return true;
  pageNav.pending = true;
  const m = $("#main");
  m.classList.add("nav-hold");
  clearTimeout(pageNav.holdTimer);
  pageNav.holdTimer = setTimeout(() => m.classList.remove("nav-hold"), 120);
  return true;
}

async function render() {
  const { share, path, page } = parseHash();
  const moved = routeChanged(JSON.stringify([share, path, page, parseHash().album || ""]));
  if (moved) { live.fresh.clear(); live.dirty = false; folderScroll.ready = null; state.cur = null; clearTimeout(prep.t); prep.place = ""; $("#thumbPrep").hidden = true;
    if (ffind.q) { ffind.q = ""; $("#ffInput").value = ""; $("#folderFind").classList.remove("has"); } }
  liveSync();
  lastNav = location.hash + JSON.stringify(history.state);
  const prevShare = state.share, prevPath = state.path;
  state.share = share; state.path = path;
  exitSelect();
  closeCtx();
  if (page || !share || moved) paintPeek();  // the preview panel belongs to a folder: leaving it closes the panel
  $("#menu").hidden = true;
  $("#backBtn").hidden = !share && !page;
  $("#toolbar").hidden = !share;
  $("#uploadFab").hidden = !share || isRemote(share);
  setTab(page === "search" ? "search" : page === "transfers" ? "transfers" : "browse");
  closeSheet();
  renderCrumbs(page);
  tabsSync();
  renderSide();
  if (moved) window.scrollTo(0, 0);
  if (page === "setup") return renderSetup();
  if (page === "certificate") return renderCertificate();
  if (!state.info) return;
  if (page === "devices") return renderDevices();
  if (page === "computer") return renderComputer();
  if (page === "add-device") return renderAddDevice();
  if (page === "drive") return renderDrive();
  if (page === "landing") return renderLanding();
  if (page === "transfers") return renderTransfersPage();
  if (page === "storage") return renderStorage();
  if (page === "pipelines") return renderPipelines();
  if (page === "drives") return renderDrives();
  if (page === "cloud") return renderCloud();
  if (page === "trash") return renderTrash();
  if (page === "activity") return renderActivity();
  if (page === "favourites") return renderFavourites();
  if (page === "albums") return renderAlbums();
  if (page === "album") return renderAlbum(parseHash().album);
  if (page === "search") return renderSearchPage();
  if (page === "timeline") return renderTimeline();
  if (page === "portals") return renderPortals();
  if (page === "share") return renderShareIn();
  if (page === "health") return renderHealth();
  if (!share) return renderHome();
  if (isDeposit(share)) return renderDeposit(share);
  // A folder opened before in this tab shows at once from what it
  // held last time, then the fresh listing is merged in (like a live update).
  const place = share + "|" + path, cached = listCache.get(place);
  const fromCache = moved && !!cached && Date.now() - cached.t < 15 * 60000;  // a refresh in place always asks
  // Drawn again in place (the same folder, already on screen): keep
  // what's there while it's asked for again, and merge what changed
  const sameFolder = !moved && !!state.entries && prevShare === share && prevPath === path && !!$("#main").querySelector(".tile, .row");
  if (sameFolder) {
    /* nothing to draw yet */
  } else if (fromCache) {
    state.entries = cached.entries.map((e) => ({ ...e }));
    state.limits = cached.limits;
    state.hereRO = cached.ro;
    renderFolder();
  } else {
    $("#main").innerHTML = skeleton(state.view);
    $("#folderStats").textContent = "";
  }
  try {
    const data = await api("/api/list", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ share, path }) });
    if (state.share !== share || state.path !== path) return;
    listKeep(place, data);
    if ((fromCache || sameFolder) && state.entries) {
      const ids = new Map(state.entries.map((e) => [e.name, e.id]));
      if (data.entries.every((e) => !ids.has(e.name) || ids.get(e.name) === e.id)) {
        await liveApply(data, share, path);
        prepStart(share, path, data.thumbs, data.thumbs_pending);
        return;
      }
      // the hub restarted since (its file addresses changed): draw it again
    }
    state.entries = data.entries;
    state.limits = data.limits || [];
    state.hereRO = !!data.readonly;  // this device's own folder rules count too
    renderFolder(fromCache);
    prepStart(share, path, data.thumbs, data.thumbs_pending);
  } catch (err) {
    $("#main").innerHTML = emptyState(ICONS.bad, "Couldn't open this folder", err.message, `<button class="btn" data-act="retry">${ICONS.refresh}Try again</button>`);
  }
}

// Placeholders while a folder loads (shadcn Skeleton).
function skeleton(view) {
  if (view === "list") return `<div class="rows">${'<div class="row"><span class="skel sk-thumb"></span><span class="skel sk-line"></span><span class="skel sk-meta"></span></div>'.repeat(8)}</div>`;
  return `<div class="folders">${'<span class="skel sk-folder"></span>'.repeat(4)}</div><h2 class="section-title"><span class="skel sk-title"></span></h2><div class="grid">${'<span class="tile"></span>'.repeat(12)}</div>`;
}
// A friendly empty state (shadcn Empty): an icon, a title, a line, actions.
// Small scenes for empty pages. Errors keep a plain icon.
const SCENE_STARS = [[14, 18, 1.2], [36, 70, .9], [58, 12, 1], [104, 84, 1.1], [132, 16, .9], [148, 58, 1.2], [24, 44, .8], [120, 66, .8]]
  .map(([x, y, r], i) => `<circle class="sc-star" cx="${x}" cy="${y}" r="${r}" data-n="${i % 4}"/>`).join("");
const SCENES = {
  planet: `<g class="sc-bob"><g transform="rotate(-14 80 50)"><path class="sc-ring" d="M44 50A36 9 0 0 1 116 50"/></g>
    <circle class="sc-body" cx="80" cy="50" r="19"/><path class="sc-shade" d="M80 31a19 19 0 0 1 0 38a24 24 0 0 0 0-38z"/>
    <g transform="rotate(-14 80 50)"><path class="sc-ring" d="M44 50A36 9 0 0 0 116 50"/></g></g>
    <circle class="sc-moon" cx="124" cy="30" r="3.2"/>`,
  dock: `<path class="sc-station" d="M14 98A72 72 0 0 1 146 98"/><path class="sc-station-in" d="M28 98A58 58 0 0 1 132 98"/>
    ${[[-52, 0], [-26, 0], [0, 1], [26, 0], [52, 0]].map(([a, empty]) => `<rect class="${empty ? "sc-berth" : "sc-pod"}" x="74" y="22" width="12" height="9" rx="2" transform="rotate(${a} 80 98)"/>`).join("")}
    <circle class="sc-beacon" cx="80" cy="14" r="2.2"/>`,
  orbit: `<path class="sc-sun" d="M80 41Q81.6 48.4 89 50Q81.6 51.6 80 59Q78.4 51.6 71 50Q78.4 48.4 80 41Z"/>
    <ellipse class="sc-path" cx="80" cy="50" rx="52" ry="19"/>
    <g transform="translate(0 32) scale(1 .36)"><g class="sc-spin"><circle class="sc-comet" cx="132" cy="50" r="3.4"/><path class="sc-tail" d="M132 50A52 52 0 0 0 118 15"/></g></g>`,
};
const SCENE_FOR = new Map();
function sceneFor(icon) {
  if (!SCENE_FOR.size) {
    for (const k of ["folder", "album", "star", "search", "dup"]) SCENE_FOR.set(ICONS[k], "planet");
    for (const k of ["usb", "link", "cloud", "upload"]) SCENE_FOR.set(ICONS[k], "dock");
    for (const k of ["trash", "clock", "paste"]) SCENE_FOR.set(ICONS[k], "orbit");
  }
  return SCENE_FOR.get(icon);
}
function emptyState(icon, title, text = "", actions = "") {
  const sc = sceneFor(icon);
  if (sc) return `<div class="empty has-scene"><svg class="scene scene-${sc}" viewBox="0 0 160 100" aria-hidden="true">${SCENE_STARS}${SCENES[sc]}</svg><b>${esc(title)}</b>${text ? `<p>${text}</p>` : ""}${actions ? `<div class="row-actions">${actions}</div>` : ""}</div>`;
  return `<div class="empty"><span class="empty-icon">${icon}</span><b>${esc(title)}</b>${text ? `<p>${text}</p>` : ""}${actions ? `<div class="row-actions">${actions}</div>` : ""}</div>`;
}
document.addEventListener("click", (e) => { if (e.target.closest("[data-act='retry']")) render(); });

/* ------------------------------------------------------------ Live folders */
// The hub says (Server-Sent Events, GET /api/live) when the folder on screen
// changed: a phone backing up, a wormhole, the network drive, another
// device. Events name no files; the page lists the folder again through the
// usual checks, then adds and removes only what changed, keeping the
// selection, the open preview and the scroll position. The folder goes to
// the hub in a POST (never in an address), and only one stream is open.
const live = { es: null, id: null, sent: "", fresh: new Map(), dirty: false, busy: false, again: false, t: 0, shareT: 0, landT: 0, landingAge: 0, freshT: 0, opened: false };
function reducedMotion() { return matchMedia("(prefers-reduced-motion: reduce)").matches; }
// Menus, dialogs and sheets fade out as they close. Everywhere closes
// them by setting .hidden, so for these the setter first leaves a copy where
// the open one was (inert, unclickable, no ids), which plays the way out and
// goes. The real element is hidden at once, so nothing that checks it waits.
const HIDDEN = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "hidden");
function leaveCopy(el) {
  if (el.hidden || reducedMotion() || !el.isConnected || !el.getClientRects().length) return;
  if (el._ghost) el._ghost.remove();
  const g = el.cloneNode(true);
  g.removeAttribute("id");
  g.querySelectorAll("[id]").forEach((x) => x.removeAttribute("id"));
  const a = el.querySelectorAll("*"), b = g.querySelectorAll("*");
  a.forEach((x, i) => { if ("value" in x && b[i] && typeof x.value === "string" && x.tagName !== "BUTTON") try { b[i].value = x.value; } catch { /* a file input */ } });
  g.inert = true;
  g.setAttribute("aria-hidden", "true");
  g.classList.add("leaving");
  el.after(g);
  a.forEach((x, i) => { if (x.scrollTop) b[i].scrollTop = x.scrollTop; });
  el._ghost = g;
  const done = () => { g.remove(); if (el._ghost === g) el._ghost = null; };
  g.addEventListener("animationend", (e) => { if (e.target === g) done(); });
  setTimeout(done, 450);
}
function armLeave(el) {
  if (!el || !HIDDEN || el._armed) return;
  el._armed = true;
  Object.defineProperty(el, "hidden", {
    configurable: true,
    get() { return HIDDEN.get.call(this); },
    set(v) {
      if (v) leaveCopy(this);
      else if (this._ghost) { this._ghost.remove(); this._ghost = null; }  // opened again: no fading copy over it
      HIDDEN.set.call(this, v);
    },
  });
}
["#menu", "#ctx", "#sheet", "#dialog", "#cmdk"].forEach((s) => armLeave($(s)));
function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }
function liveWant() {
  const { share, path, page } = parseHash();
  const want = { landing: !isView() };
  if (!page && share && !isDeposit(share)) Object.assign(want, { share, path });
  return want;
}
function liveConnect() {
  if (live.es || !window.EventSource || !state.info || $("#app").hidden) return;
  const es = live.es = new EventSource("/api/live");
  es.addEventListener("hello", (e) => {
    try { live.id = JSON.parse(e.data).id; } catch { return; }
    live.sent = "";
    liveSync();
    if (live.opened) { liveChanged(); liveLanding(); }  // back after a drop: catch up on what was missed
    live.opened = true;
  });
  es.addEventListener("folder", () => liveChanged());
  es.addEventListener("landing", () => liveLanding());
  // A phone (or another browser) is sending files: In transit, the dock and the Starmap follow
  es.addEventListener("transfers", () => { clearTimeout(live.xferT); live.xferT = setTimeout(pollJobs, 250); });
  es.onerror = () => {
    if (es.readyState !== EventSource.CLOSED) return;  // the browser retries by itself
    if (live.es === es) { live.es = null; live.id = null; }
    setTimeout(liveConnect, 5000);
  };
}
function liveClose() {
  if (live.es) live.es.close();
  live.es = null; live.id = null; live.sent = "";
}
async function liveSync() {
  if (!live.es) return liveConnect();
  if (!live.id) return;
  const want = liveWant(), key = JSON.stringify(want);
  if (key === live.sent) return;
  live.sent = key;
  try {
    await api("/api/live/watch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: live.id, ...want }), noStepup: true });
  } catch (err) {
    if (err.status === 404 && live.sent === key) { liveClose(); liveConnect(); }  // the stream ended: open a new one
  }
}
function liveChanged() {
  clearTimeout(live.t);
  live.t = setTimeout(() => {
    if (document.hidden) { live.dirty = true; return; }
    liveRefreshFolder();
  }, 300);
}
function liveLanding() {
  // the sidebar's Airlock count, at most every few seconds
  clearTimeout(live.shareT);
  live.shareT = setTimeout(async () => {
    if (document.hidden) return;
    try { state.info = await api("/api/shares"); renderSide(); } catch {}
  }, 2500);
  if (parseHash().page === "landing" && !document.hidden) {
    clearTimeout(live.landT);
    live.landT = setTimeout(() => renderLanding(true).catch(() => {}), 250);
  }
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  if (live.dirty) { live.dirty = false; liveRefreshFolder(); }
  if (parseHash().page === "landing") renderLanding(true).catch(() => {});
});
// Not while someone is dragging, has a menu, a dialog or the viewer open, or is typing in the page.
function liveHold() {
  return !!(topLayer() || dragEntries || !$("#ctx").hidden || document.querySelector("#main input:focus, #main textarea:focus, #main [contenteditable]:focus"));
}
async function liveRefreshFolder() {
  const { share, path, page } = parseHash();
  if (page || !share || share !== state.share || path !== state.path || !state.entries) return;
  if (live.busy) { live.again = true; return; }
  if (liveHold()) {
    live.dirty = true;
    clearTimeout(live.t);
    live.t = setTimeout(() => { if (live.dirty) { live.dirty = false; liveRefreshFolder(); } }, 1500);
    return;
  }
  live.busy = true;
  try {
    let data;
    try {
      data = await api("/api/list", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ share, path }) });
    } catch (err) {
      if (state.share === share && state.path === path && !parseHash().page && (err.status === 404 || err.status === 400)) liveGone();
      return;
    }
    if (state.share !== share || state.path !== path || parseHash().page) return;
    listKeep(share + "|" + path, data);
    await liveApply(data, share, path);
  } finally {
    live.busy = false;
    if (live.again) { live.again = false; liveChanged(); }
  }
}
function liveGone() {
  $("#main").innerHTML = emptyState(ICONS.folder, "This folder was moved or deleted", "It changed somewhere else while it was open here.",
    `<button class="btn" data-live-up>Go up a level</button>`);
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-live-up]")) return;
  const parts = state.path.split("/").filter(Boolean); parts.pop();
  go(state.share, parts.join("/"));
});
async function liveApply(data, share, path) {
  const sig = (e) => `${e.dir ? 1 : 0}|${e.size}|${e.mtime}`;
  const before = new Map(state.entries.map((e) => [e.name, e]));
  const names = new Set(data.entries.map((e) => e.name));
  data.entries.forEach((e) => decorate(e, share, path));
  const added = data.entries.filter((e) => !before.has(e.name));
  const changed = data.entries.filter((e) => before.has(e.name) && sig(before.get(e.name)) !== sig(e));
  const removed = state.entries.filter((e) => !names.has(e.name));
  const ro = !!data.readonly;
  if (!added.length && !changed.length && !removed.length && ro === state.hereRO) return;
  // fade out what went
  const goneKeys = new Set(removed.map((e) => e.key));
  const going = [...$("#main").querySelectorAll("[data-key]")].filter((x) => goneKeys.has(x.dataset.key));
  going.forEach((x) => x.classList.add("live-out"));
  if (going.length && !reducedMotion()) {
    await sleep(220);
    if (state.share !== share || state.path !== path || parseHash().page) return;
  }
  // keep the first thing on screen where it was
  const bar = 72;
  const anchor = [...$("#main").querySelectorAll("[data-key]")].find((x) => !goneKeys.has(x.dataset.key) && x.getBoundingClientRect().bottom > bar);
  const anchorKey = anchor && anchor.dataset.key, anchorTop = anchor && anchor.getBoundingClientRect().top, y = scrollY;
  for (const k of goneKeys) state.selected.delete(k);
  const curGone = state.cur && goneKeys.has(state.cur);
  for (const e of added) live.fresh.set(e.key, "in");
  for (const e of changed) live.fresh.set(e.key, "ch");
  state.entries = data.entries;
  state.limits = data.limits || [];
  state.hereRO = ro;
  liveReuse(() => renderFolder(true));
  if (curGone) { state.cur = null; paintPeek(); }
  if (state.selecting) updateSel();
  const at = anchorKey && VW && VW.pos.get(anchorKey);
  const a = !at && anchorKey && $("#main").querySelector(`[data-key="${CSS.escape(anchorKey)}"]`);
  if (at) {
    // a big folder draws only what's near the screen: work out where the anchor is now
    const x = VW.secs[at[0]];
    scrollBy(0, x.el.getBoundingClientRect().top + Math.floor(at[1] / x.cols) * x.rowH - anchorTop);
    vwPaint();
  } else if (a) scrollBy(0, a.getBoundingClientRect().top - anchorTop);
  else scrollTo(0, y);
  liveAnnounce(added.length, removed.length);
  clearTimeout(live.freshT);
  live.freshT = setTimeout(() => {
    live.fresh.clear();
    $("#main").querySelectorAll(".live-in, .live-ch").forEach((x) => x.classList.remove("live-in", "live-ch"));
  }, 1600);
}
// Redraw, then put back the elements that didn't change, so their pictures
// don't load again and nothing flickers.
function liveReuse(draw) {
  const old = new Map();
  for (const el of $("#main").querySelectorAll("[data-key]")) old.set(el.dataset.key, el);
  draw();
  for (const el of [...$("#main").querySelectorAll("[data-key]")]) {
    const o = old.get(el.dataset.key);
    if (!o || o === el || live.fresh.has(el.dataset.key) || o.classList.contains("live-out")) continue;
    if (liveNodeSig(o) !== liveNodeSig(el)) continue;
    if (el.dataset.idx !== undefined) o.dataset.idx = el.dataset.idx;
    el.replaceWith(o);
  }
  paintMarks();
}
function liveNodeSig(el) {
  const c = el.cloneNode(true);
  c.querySelectorAll("[data-size-of]").forEach((x) => { x.textContent = ""; });
  const m = c.querySelector("img, video");
  return [el.tagName, el.className.includes("icon-tile"), el.dataset.id || "", c.textContent, m ? m.dataset.tk || m.getAttribute("src") : ""].join("␟");
}
// Screen readers hear a short summary, not every file.
let liveSayT = 0, liveSayN = [0, 0];
function liveAnnounce(add, rem) {
  liveSayN[0] += add; liveSayN[1] += rem;
  clearTimeout(liveSayT);
  liveSayT = setTimeout(() => {
    const [a, r] = liveSayN; liveSayN = [0, 0];
    const el = $("#liveSay"); if (!el) return;
    el.textContent = [a && `${a} item${a === 1 ? "" : "s"} arrived`, r && `${r} item${r === 1 ? "" : "s"} removed`].filter(Boolean).join(", ");
  }, 1500);
}

// Keep device status fresh (online/offline, Inbox and landing counts).
let sharesTimer;
function pollShares() {
  clearTimeout(sharesTimer);
  sharesTimer = setTimeout(async () => {
    if (!document.hidden && !$("#app").hidden) {
      try {
        const had = state.info && state.info.handover;
        state.info = await api("/api/shares"); renderSide(); if (!state.share && !parseHash().page) renderHome();
        eventToasts(state.info.events || []);
        if (state.info.handover && !had) toast(`${state.info.handover.name} wants to become the hub`, { type: "info", desc: "Only approve it if you started this on that computer.", action: { label: "Review", fn: approveHandover } });
      } catch {}
    }
    pollShares();
  }, 15000);
}

// The space theme's names, each with the plain words it stands for. Menu ›
// "Plain names" shows only the plain words. Buttons always say what they do.
const NAMES = {
  home: ["Starmap", "Overview"], hub: ["the Gateway", "the hub"], planets: ["Planets", "Linked computers"],
  shuttles: ["Shuttles", "Phones and tablets"], inbox: ["Arrivals", "Inbox"], landing: ["Airlock", "Landing zone"],
  transfers: ["In transit", "Transfers"], pipelines: ["Wormholes", "Pipelines"], cloud: ["Stars", "Cloud accounts"],
  storage: ["Cargo hold", "Storage"], drives: ["Cargo pods", "External drives"], away: ["Off-world mode", "Away mode"],
  clip: ["Portals", "Shared clipboard"], guests: ["Visitors", "Guest links"], activity: ["Flight log", "Activity log"],
  health: ["Diagnostics", "Health"], pair: ["Pair a shuttle", "Pair a phone or tablet"],
};
// Page headers are one line (the themed name with its plain words
// as a small tag beside it) and one short sentence. Placards label sections, not
// page headers.
function plainNames() { return localGet("plainNames") === "1"; }
function N(k) { const v = NAMES[k]; return v ? v[plainNames() ? 1 : 0] : k; }
function NPlain(k) { return NAMES[k] ? NAMES[k][1] : k; }
// A page heading: the themed name, with the plain words under it.
function TH(k) { return plainNames() || N(k) === NPlain(k) ? esc(NPlain(k)) : `${esc(N(k))}<small class="plain-tag">${esc(NPlain(k))}</small>`; }
// A page's one-line intro. Longer explanations sit behind a "More" button.
function lede(short, more = "") {
  if (!more) return `<p class="lede">${short}</p>`;
  return `<p class="lede">${short} <button type="button" class="about-btn" data-about aria-expanded="false">${ICONS.info}<span>More</span></button></p><div class="about" hidden>${more}</div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-about]");
  if (!b) return;
  const box = b.closest(".lede").nextElementSibling;
  if (!box || !box.classList.contains("about")) return;
  box.hidden = !box.hidden;
  b.setAttribute("aria-expanded", String(!box.hidden));
  b.querySelector("span").textContent = box.hidden ? "More" : "Less";
});
const PAGE_KEYS = { portals: "clip", landing: "landing", transfers: "transfers", storage: "storage", cloud: "cloud", activity: "activity", pipelines: "pipelines", drives: "drives", "add-device": "pair", health: "health" };
const PAGE_PLAIN = { certificate: "This device's certificate", setup: "Set up this device", devices: "Devices", search: "Search", timeline: "Timeline", drive: "Network drive", trash: "Trash", favourites: "Favourites", albums: "Albums", album: "Album", computer: "This computer" };
const PAGE_TITLES = new Proxy({}, { get: (_, k) => PAGE_KEYS[k] ? N(PAGE_KEYS[k]) : PAGE_PLAIN[k] || "" });

/* ------------------------------------------------------------ devices model */

// Every computer whose folders you can browse: this hub first, then each
// linked computer. Each gets its own colour so they're easy to tell apart.
function hueFor(id) {
  if (id === "hub") return 0;
  let h = 0;
  for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return 1 + (h % 5);
}
function devices() {
  const i = state.info;
  if (!i) return [];
  const list = [{ id: "hub", name: i.name, kind: "hub", online: true, hue: 0,
    shares: i.shares.map((s) => ({ id: s.name, name: s.name, quick: s.name === i.upload_share, readonly: !!s.readonly, drive: !!(i.drive_shares || {})[s.name] })) }];
  for (const l of i.links || []) {
    list.push({ id: l.id, name: l.name, kind: l.cloud ? "cloud" : "link", online: l.online, hue: hueFor(l.id), cloud: l.cloud || null,
      remote: !!l.remote, pending: !!l.pending, phone: l.phone || null,
      shares: l.shares.map((n) => ({ id: `@link:${l.id}:${n}`, name: n, deposit: (l.deposit || []).includes(n), drive: ((i.link_drives || {})[l.id] || []).includes(n) })) });
  }
  return list;
}
function deviceOf(share) {
  if (isRemote(share)) return devices().find((d) => d.id === share.split(":")[1]);
  return devices()[0];
}
function chip(dev) {
  return `<span class="chip-dev hue-${dev.hue}">${dev.kind === "hub" ? ICONS.hub : dev.kind === "cloud" ? ICONS.cloud : dev.phone ? ICONS.phone : esc((dev.name.trim()[0] || "?").toUpperCase())}</span>`;
}
function folderName(share) { return isRemote(share) ? share.split(":").slice(2).join(":") : share === "@inbox" ? "Inbox" : share === "@pc" ? "This PC" : share; }

// Breadcrumb (shadcn Breadcrumb): device › folder › … › current. Deep paths
// fold the middle into "…", which opens a menu of the hidden levels.
const SEP = `<span class="sep" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M9 6l6 6-6 6"/></svg></span>`;
function renderCrumbs(page) {
  const c = $("#crumbs");
  let parts = [];
  if (page) parts = [`<a href="#/" data-go="home">${esc(N("home"))}</a>`, `<a href="#/${page}">${PAGE_TITLES[page]}</a>`];
  else if (state.share) {
    const dev = state.share === "@inbox" ? null : deviceOf(state.share);
    if (dev) parts.push(`<a href="#/" data-go="home">${chip(dev)}${esc(dev.name)}</a>`);
    parts.push(navLink(state.share, "", esc(folderName(state.share))));
    let acc = "";
    for (const part of state.path.split("/").filter(Boolean)) {
      acc = joinPath(acc, part);
      parts.push(navLink(state.share, acc, esc(part)));
    }
    const phone = matchMedia("(max-width: 860px)").matches;
    const keep = phone ? 2 : 4;
    if (parts.length > keep + 1) {
      const hidden = parts.slice(1, parts.length - (keep - 1));
      state.crumbHidden = hidden;
      parts = [parts[0], `<button class="crumb-more" data-crumb-more aria-label="Show hidden folders">…</button>`, ...parts.slice(parts.length - (keep - 1))];
    }
  } else parts = [`<a href="#/" data-go="home">${esc(N("home"))}</a>`];
  c.innerHTML = parts.join(SEP);
  c.scrollLeft = c.scrollWidth;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-crumb-more]");
  if (!b) return;
  e.stopPropagation();
  const r = b.getBoundingClientRect();
  openCtx(r.left, r.bottom + 6, (state.crumbHidden || []).map((h) => h.replace('class=""', 'class="ctx-link"').replace(/^<a /, '<a role="menuitem" ').replace(/>(.*)<\/a>$/, `>${ICONS.folder}<span class="lbl">$1</span></a>`)).join(""));
});
// Folders on a linked computer are named "@link:<id>:<folder>". They can be
// browsed, viewed, saved, shared and copied, but not changed from here.
function isRemote(share) { return typeof share === "string" && share.startsWith("@link:"); }
function shareLabel(share) {
  if (share === "@inbox") return "Inbox";
  if (share === "@pc") return "This PC";
  if (isRemote(share)) {
    const [, id, ...rest] = share.split(":");
    const l = ((state.info && state.info.links) || []).find((x) => x.id === id);
    return `${l ? l.name : "Other computer"} › ${rest.join(":")}`;
  }
  return share;
}
function navLink(share, path, inner, cls = "", tip = "") {
  return `<a href="#/browse" class="${cls}" data-go="folder" data-share="${esc(share)}" data-path="${esc(path)}" data-drop-share="${esc(share)}" data-drop-path="${esc(path)}"${tip ? ` data-tip="${esc(tip)}" data-tip-side="right"` : ""}>${inner}</a>`;
}

/* ------------------------------------------------------------ sidebar */

function closedDevs() { try { return JSON.parse(localGet("closed") || "[]"); } catch { return []; } }
function devStatus(d) {
  if (d.kind === "hub") return state.info.away ? `<span class="dot on"></span>Away mode · this laptop` : `<span class="dot on"></span>This hub · ${accessOf(d)}`;
  if (d.kind === "cloud") {
    if (d.online) return `<span class="dot on"></span>Google Drive · ${accessOf(d)}`;
    return `<span class="dot${d.cloud.state === "signed_out" ? " bad" : ""}"></span>${d.cloud.state === "signed_out" ? "Sign in again" : "Google Drive · offline"}`;
  }
  if (d.remote) {
    if (d.pending) return `<span class="dot"></span>Waiting for your approval`;
    return d.online ? `<span class="dot on"></span>Remote (outbound channel)` : `<span class="dot"></span>Remote computer offline`;
  }
  return d.online ? `<span class="dot on"></span>Online · ${accessOf(d)}` : `<span class="dot"></span>Offline`;
}
function folderItem(dev, f, extra = "") {
  const on = state.share === f.id && !parseHash().page ? " on" : "";
  const ro = f.deposit ? `<span class="ro" data-tip="Takes files, never shows them">${ICONS.upload}</span>` : !writable(f.id) ? `<span class="ro" data-tip="Read only">${ICONS.lock}</span>` : "";
  return navLink(f.id, "", `${f.quick ? ICONS.upload : f.drive ? ICONS.usb : ICONS.folder}<span>${esc(f.name)}</span>${ro}${extra}`, "nav-item" + on, `${dev.name} › ${f.name}${f.drive ? " (external drive)" : ""}`);
}
function sideLink(href, icon, label, on, badge = "") {
  // label is a NAMES key (themed name, plain words beside it) or plain text.
  const themed = NAMES[label], text = themed ? N(label) : label;
  const always = themed && !plainNames() && NAMES[label][0] !== NAMES[label][1] ? " data-tip-always" : "";
  return `<a class="nav-item${on ? " on" : ""}" href="${href}" data-tip="${esc(themed ? NPlain(label) : label)}" data-tip-side="right"${always}>${icon}<span>${esc(text)}</span>${badge}</a>`;
}
function renderSide() {
  const i = state.info;
  if (!i) return;
  const devs = devices();
  const closed = closedDevs();
  const nFolders = devs.reduce((n, d) => n + (d.online ? d.shares.length : 0), 0);
  $("#brandSub").textContent = i.away ? `${N("away")} · ${nFolders} folders` : `${devs.length} device${devs.length === 1 ? "" : "s"} · ${nFolders} folders`;
  const page = parseHash().page;
  let html = "";
  // Pinned folders, at the top (right-click a folder to pin it)
  const pinned = pins();
  if (pinned.length) {
    html += `<div class="label">Pinned<span class="count num">${pinned.length}</span></div><div class="pins">` + pinned.map((p) => {
      const where = p.share === "@pc" ? "This PC" : isRemote(p.share) ? ((devs.find((d) => d.shares.some((s) => s.id === p.share)) || {}).name || "") : (i.name || "");
      const on = state.share === p.share && state.path === p.path && !page;
      return `<div class="pin-item">${navLink(p.share, p.path, `${ICONS.pin}<span>${esc(pinLabel(p))}</span>`, "nav-item" + (on ? " on" : ""),
        `${pinLabel(p)}${where ? ` · on ${where}` : ""}${p.path ? ` · ${folderName(p.share)}/${p.path}` : ""}`)}${isView() ? "" : `<button type="button" class="pin-x" data-unpin="${esc(p.share)}" data-unpin-path="${esc(p.path)}" aria-label="Unpin ${esc(pinLabel(p))}">${ICONS.x}</button>`}</div>`;
    }).join("") + `</div><div class="sep-rail"></div>`;
  }
  html += `<div class="label">Devices<span class="count num">${devs.filter((d) => d.online).length}/${devs.length}</span></div>`;
  for (const d of devs) {
    html += `<div class="dev${closed.includes(d.id) ? " closed" : ""}">
      <button class="dev-head" data-toggle-dev="${esc(d.id)}" aria-label="Show or hide folders on ${esc(d.name)}" data-tip="${esc(d.name)}" data-tip-side="right">${chip(d)}
        <span class="dev-name"><b>${esc(d.name)}</b><small>${devStatus(d)}</small></span>${ICONS.caret}</button>
      <div class="dev-folders">${d.kind === "hub" && i.pc ? navLink("@pc", "", `${ICONS.computer}<span>This PC</span>`, "nav-item sub pc-item" + (state.share === "@pc" ? " on" : ""), "This PC: every folder on this computer (only you, here)") : ""}${d.online
        ? (d.shares.length ? d.shares.map((f) => folderItem(d, f)).join("") : d.kind === "cloud" ? `<a class="nav-empty" href="#/cloud">Choose Drive folders</a>` : `<div class="nav-empty">No folders shared yet</div>`)
        : d.kind === "cloud" ? `<a class="nav-empty" href="#/cloud">${d.cloud.state === "signed_out" ? "Google signed it out. Sign in again" : "Can't reach Google right now"}</a>`
        : d.remote ? (d.pending ? `<a class="nav-empty" href="#/devices">Approve it in Devices to browse</a>` : `<div class="nav-empty">Comes back by itself when its tailnet is up</div>`)
        : `<div class="nav-empty">Open the Stargate app on it to browse</div>`}</div></div>`;
  }
  for (const p of i.peers || []) {
    html += `<a class="nav-item" rel="noreferrer noopener" href="${esc(p.url)}">${ICONS.ext}<span>${esc(p.name || p.url)}</span></a>`;
  }
  const live = xfer.active();
  // Three short groups, one line per row. The plain words for themed
  // names show as a tooltip (and on the page itself), not beside every row.
  html += `<div class="sep-rail"></div><div class="label">Library</div>
    ${navLink("@inbox", "", `${ICONS.inbox}<span>${esc(N("inbox"))}</span>${i.inbox ? `<b class="badge-n num">${i.inbox}</b>` : ""}`, "nav-item" + (state.share === "@inbox" ? " on" : ""), NPlain("inbox"))}
    ${isView() ? "" : sideLink("#/portals", ICONS.paste, "clip", page === "portals")}
    ${sideLink("#/favourites", ICONS.star, "Favourites", page === "favourites")}
    ${sideLink("#/albums", ICONS.album, "Albums", page === "albums" || page === "album")}
    ${sideLink("#/timeline", ICONS.timeline, "Timeline", page === "timeline")}
    ${sideLink("#/search", ICONS.search, "Search", page === "search")}
    <button class="nav-item" data-act="send-from" data-tip="Send files from this device" data-tip-side="right">${ICONS.send}<span>Send files…</span></button>
    <div class="sep-rail"></div><div class="label">Activity</div>
    ${sideLink("#/transfers", ICONS.xfer, "transfers", page === "transfers", live ? `<b class="badge-n live num">${live}</b>` : "")}
    ${isView() ? "" : sideLink("#/landing", ICONS.shield, "landing", page === "landing", i.landing ? `<b class="badge-n alert num">${i.landing}</b>` : "")}
    ${isView() ? "" : sideLink("#/activity", ICONS.clock, "activity", page === "activity")}
    ${isView() ? "" : sideLink("#/trash", ICONS.trash, "Trash", page === "trash")}
    <div class="sep-rail"></div><div class="label">Systems</div>
    ${isView() ? `<div class="nav-empty">${ICONS.lock} View-only device: it can look and save, not change.</div>` : ""}
    ${i.here ? sideLink("#/computer", ICONS.hub, "This computer", page === "computer", i.connection ? `<i class="conn-dot on" aria-hidden="true" data-tip="Connected"></i>` : `<b class="badge-n alert">off</b>`) : ""}
    ${isView() ? "" : sideLink("#/health", ICONS.pulse, "health", page === "health", healthBadge(i.health))}
    ${isView() ? "" : sideLink("#/devices", ICONS.link, "Devices", page === "devices" || page === "add-device")}
    ${sideLink("#/storage", ICONS.storage, "storage", page === "storage", i.scrub_problems ? `<b class="badge-n alert num">${i.scrub_problems}</b>` : "")}
    ${isView() ? "" : sideLink("#/drives", ICONS.usb, "drives", page === "drives", (i.events || []).some((e) => e.type === "drive" && e.kind === "new") ? `<b class="badge-n alert num">new</b>` : "")}
    ${sideLink("#/pipelines", ICONS.flow, "pipelines", page === "pipelines", (i.events || []).some((e) => e.type === "pipeline" && e.kind === "review") ? `<b class="badge-n alert num">!</b>` : "")}
    ${!isView() && i.cloud ? sideLink("#/cloud", ICONS.cloud, "cloud", page === "cloud") : ""}`;
  // Only rewrite what changed, and keep the sidebar's scroll position and
  // keyboard focus when it is rewritten.
  const nav = $("#sideNav");
  if (nav._html === html) return;
  const top = nav.scrollTop, a = document.activeElement;
  const key = a && nav.contains(a) ? ["href", "data-toggle-dev", "data-act", "data-share"].map((k) => a.getAttribute(k) && `[${k}="${CSS.escape(a.getAttribute(k))}"]`).find(Boolean) : null;
  nav.innerHTML = html; nav._html = html;
  nav.scrollTop = top;
  if (key) { const b = nav.querySelector(key); if (b) b.focus({ preventScroll: true }); }
}
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-toggle-dev]");
  if (t) {
    if ($("#app").classList.contains("side-collapsed")) return setSide(false);
    const id = t.dataset.toggleDev;
    const closed = closedDevs();
    const k = closed.indexOf(id);
    if (k >= 0) closed.splice(k, 1); else closed.push(id);
    localSet("closed", JSON.stringify(closed));
    t.parentElement.classList.toggle("closed");
    return;
  }
  if (e.target.closest("[data-act='send-from']")) $("#sendFromDeviceBtn").click();
  const u = e.target.closest("[data-unpin]");
  if (u) togglePin(u.dataset.unpin, u.dataset.unpinPath);
});

// Ctrl/⌘+B folds the sidebar into a rail of icons (with tooltips), like shadcn's Sidebar.
function setSide(collapsed) {
  $("#app").classList.toggle("side-collapsed", collapsed);
  localSet("side", collapsed ? "rail" : "open");
  hideTip();
}
setSide(localGet("side") === "rail");
$("#sideToggle").addEventListener("click", () => setSide(!$("#app").classList.contains("side-collapsed")));
$("#railTheme").addEventListener("click", () => {
  const order = ["system", "light", "dark"], cur = localGet("theme") || "system";
  const next = order[(order.indexOf(cur) + 1) % 3];
  localSet("theme", next); applyTheme(next);
  toast(`Theme: ${{ system: "Auto", light: "Light", dark: "Dark" }[next]}`, 1500);
});

/* ------------------------------------------------------------ tooltips */

// One tooltip for every icon button (shadcn Tooltip): shown after a short
// hover or on keyboard focus, never on touch.
var tipTimer = null;  // var: setSide() runs at load, before this line
function showTip(el) {
  let text = el.dataset.tip;
  if (!text) return;
  const side = el.dataset.tipSide;
  // Sidebar tooltips only matter when it's folded to icons.
  if (side === "right" && !$("#app").classList.contains("side-collapsed") && !("tipAlways" in el.dataset)) return;
  const tip = $("#tip");
  tip.innerHTML = esc(text) + (el.dataset.kbd ? `<kbd>${esc(el.dataset.kbd.replace("Ctrl ", MOD))}</kbd>` : "");
  tip.hidden = false;
  const r = el.getBoundingClientRect(), t = tip.getBoundingClientRect();
  let x, y;
  if (side === "right") { x = r.right + 8; y = r.top + r.height / 2 - t.height / 2; }
  else { x = r.left + r.width / 2 - t.width / 2; y = r.bottom + 6; if (y + t.height > innerHeight - 8) y = r.top - t.height - 6; }
  tip.style.left = Math.max(8, Math.min(x, innerWidth - t.width - 8)) + "px";
  tip.style.top = Math.max(8, y) + "px";
}
function hideTip() { clearTimeout(tipTimer); $("#tip").hidden = true; }
document.addEventListener("pointerover", (e) => {
  if (e.pointerType === "touch") return;
  const el = e.target.closest && e.target.closest("[data-tip]");
  if (!el) return hideTip();
  if (el.contains(e.relatedTarget)) return;
  hideTip();
  tipTimer = setTimeout(() => showTip(el), 450);
});
document.addEventListener("focusin", (e) => { const el = e.target.closest && e.target.closest("[data-tip]"); if (el && el.matches(":focus-visible")) showTip(el); });
document.addEventListener("focusout", hideTip);
document.addEventListener("pointerdown", hideTip, true);
window.addEventListener("scroll", hideTip, { passive: true, capture: true });

/* ------------------------------------------------------------ overview */

function renderHome() {
  const i = state.info;
  // The map's element is moved into the new page, not rebuilt; remember what
  // had keyboard focus inside it, because moving a node drops focus.
  state.smFocus = state.sm && state.sm.el.contains(document.activeElement) ? document.activeElement : null;
  const devs = devices(), comps = devs.filter((d) => !d.phone);  // a phone's folders aren't a computer
  const online = comps.filter((d) => d.online).length;
  const folders = devs.reduce((n, d) => n + (d.online ? d.shares.length : 0), 0);
  const idx = i.search, indexed = idx ? idx.devices.reduce((n, d) => n + (d.count || 0), 0) : 0;
  const mapOff = localGet("starmap") === "0";
  let html = awayBanner() + `<div class="hello"><div><h1>${esc(i.name)}${plainNames() ? "" : `<small class="plain-tag">${esc(i.away ? N("away") : N("hub"))}</small>`}</h1>
    <p>${i.away ? `${esc(N("away"))}: your phone talks straight to this laptop. Files you send here go to ${esc(i.away.hub)} when you're home.` : `On your home network only · ${online} of ${comps.length} computer${comps.length === 1 ? "" : "s"} online · ${folders} folder${folders === 1 ? "" : "s"} · ${indexed.toLocaleString()} files searchable`}</p></div>
    <span class="hello-acts">${mapOff ? "" : `<button class="btn ghost small" data-sm-hide title="Hide the 3D map (it uses the graphics card)">Hide map</button>`}</span></div>`;
  if (!isView()) html += `<div id="portalSlot"></div>`;
  html += `<section class="sm-box" id="smBox" aria-label="${esc(N("home"))}"></section>`;
  const alerts = [];
  if (i.connection === false) alerts.push(`<a class="alert bad" href="#/computer">${ICONS.hub}<span><b>The connection is off</b><small>Phones and other computers can't reach ${esc(i.name)}; only this computer's browser can. Turn it on in This computer.</small></span></a>`);
  const mc = (state.me && state.me.cert) || {};
  if (mc.required && !mc.present && !mc.local && mc.transition_until) alerts.push(`<a class="alert warn" href="#/certificate">${ICONS.shield}<span><b>Install this device's certificate</b><small>From ${fmtDate(mc.transition_until)}, devices without one can't connect.</small></span></a>`);
  if (i.handover) alerts.push(`<button class="alert warn" data-handover>${ICONS.hub}<span><b>${esc(i.handover.name)} wants to become the hub</b><small>Approve hub switch: type the code shown on that computer.</small></span></button>`);
  if (i.scrub_problems) alerts.push(`<a class="alert bad" href="#/storage">${ICONS.pulse}<span><b>${i.scrub_problems} file${i.scrub_problems === 1 ? "" : "s"} changed without being saved</b><small>The integrity check found the same size and date but different contents: possible disk damage. See Storage.</small></span></a>`);
  if (i.landing) alerts.push(`<a class="alert bad" href="#/landing">${ICONS.shield}<span><b>${i.landing} file${i.landing === 1 ? "" : "s"} held in the landing zone</b><small>Flagged or not yet checked. Review them.</small></span></a>`);
  if (i.inbox) alerts.push(navLink("@inbox", "", `${ICONS.inbox}<span><b>${i.inbox} file${i.inbox === 1 ? "" : "s"} in your Inbox</b><small>Sent to this device</small></span>`, "alert"));
  if (xfer.active()) alerts.push(`<a class="alert" href="#/transfers">${ICONS.xfer}<span><b>${xfer.active()} transfer${xfer.active() === 1 ? "" : "s"} in progress</b><small class="num">${esc(xfer.summary())}</small></span></a>`);
  if (alerts.length) html += `<div class="alerts">${alerts.join("")}</div>`;
  // Favourites, Albums and the device cards repeat the sidebar, so a wide
  // screen with the sidebar open shows only the map.
  html += `<div class="home-dup${mapOff ? " keep" : ""}"><div class="folders lib-row"><a class="folder" href="#/favourites">${ICONS.star}<span>Favourites</span><small class="muted num">${(state.coll.favs || []).length}</small></a>
    <a class="folder" href="#/albums">${ICONS.album}<span>Albums</span><small class="muted num">${(state.coll.albums || []).length}</small></a></div>`;
  html += `<h2 class="section-title">Devices</h2><div class="devgrid">`;
  for (const d of devs) {
    html += `<section class="devcard${d.online ? "" : " offline"}">
      <div class="devcard-head">${chip(d)}<div><b>${esc(d.name)}</b><small>${devStatus(d)}</small></div></div>
      <div class="devcard-folders">${d.online
        ? (d.shares.length ? d.shares.map((f) => folderItem(d, f, ICONS.chev)).join("") : `<div class="nav-empty">Connected, but not sharing any folders yet.</div>`)
        : `<div class="nav-empty">Offline. Start Stargate on ${esc(d.name)} to see its folders.</div>`}</div></section>`;
  }
  html += `</div>`;
  if (!(i.links || []).filter((l) => !l.cloud).length && !i.away) html += emptyState(ICONS.link, "Link a laptop", "Link your other computers to browse their folders here, search them all at once, and copy files between them.", `<a class="btn" href="#/devices">${ICONS.plus}Link a computer</a>`);
  if (i.peers && i.peers.length) {
    html += `<h2 class="section-title">Other hubs</h2><div class="folders">` +
      i.peers.map((p) => `<a class="folder" rel="noreferrer noopener" href="${esc(p.url)}">${ICONS.ext}<span>${esc(p.name || p.url)}</span></a>`).join("") + `</div>`;
  }
  html += `</div>`;
  $("#main").innerHTML = html;
  mountHomePortal();
  mountStarmap();
}

/* ------------------------------------------------------------ Starmap (home) */
// The 3D map lives in one element that is moved back into each new home page,
// so re-rendering the page doesn't rebuild the WebGL scene.
const SM_LIBS = ["/vendor/three/three.bundle.min.js", "/starmap.js"];
let smLoading = null, smTimer = 0;
function loadScript(src) {
  return new Promise((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => bad(new Error(`Couldn't load ${src}`)); document.head.appendChild(s); });
}
function smLibs() {
  if (!smLoading) smLoading = SM_LIBS.reduce((p, src) => p.then(() => loadScript(src)), Promise.resolve()).catch((e) => { smLoading = null; throw e; });
  return smLoading;
}
async function mountStarmap() {
  const box = $("#smBox");
  if (!box) return;
  if (localGet("starmap") === "0") {
    box.innerHTML = `<div class="sm-off"><span>${esc(N("home"))} is hidden.</span><button class="btn small" data-sm-show>Show the 3D map</button></div>`;
    return;
  }
  if (state.sm) {
    box.replaceWith(state.sm.el); state.sm.el.id = "smBox";
    if (state.smFocus && state.sm.el.contains(state.smFocus)) state.smFocus.focus({ preventScroll: true });
    state.smFocus = null;
    refreshStarmap(); return;
  }
  box.innerHTML = `<div class="sm-loading">${ICONS.spin}Drawing the ${esc(N("home"))}…</div>`;
  try { await smLibs(); } catch (err) { box.innerHTML = `<div class="sm-off"><span>${esc(err.message)}</span></div>`; return; }
  const el = $("#smBox");
  if (!el || state.sm) return mountStarmap();
  el.innerHTML = "";
  const map = window.Starmap.mount(el, { onAction: smAction });
  state.sm = { el, map };
  refreshStarmap();
}
function smAction(act, arg) {
  if (act === "page") location.hash = "#/" + arg;
  else if (act === "go") go(arg);
  else if (act === "browse") {
    const d = devices().find((x) => x.id === arg) || devices()[0];
    if (d && d.shares.length) go(d.shares[0].id); else location.hash = "#/devices";
  }
}
async function smModel() {
  const i = state.info, devs = devices(), now = Date.now() / 1000;
  const opt = (p, body) => (body ? postJSON(p, body) : api(p)).catch(() => null);
  const [st, dv, dr, pl, act] = await Promise.all([opt("/api/storage"), isView() ? null : opt("/api/devices"), opt("/api/drives"), opt("/api/pipelines"), isView() ? null : api("/api/activity", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", noStepup: true }).catch(() => null)]);
  const links = i.links || [];
  // A phone sharing its folders is its shuttle, not a planet too
  // (view-only sign-ins don't get the device list: there it stays a planet)
  const paired = new Set(((dv && dv.devices) || []).filter((d) => !d.host).map((d) => d.id));
  const planets = devs.filter((d) => d.kind === "link" && !d.remote && !(d.phone && paired.has(d.phone))).map((d) => { const l = links.find((x) => x.id === d.id) || {};
    return { id: d.id, name: d.name, on: d.online, shares: d.shares.map((f) => f.name).join(", "), seen: l.last_seen ? ago(l.last_seen) : "" }; });
  const stars = devs.filter((d) => d.kind === "cloud" || d.remote).map((d) => ({ id: d.id, name: d.name, on: d.online, type: d.kind === "cloud" ? "cloud" : "remote",
    sub: d.kind === "cloud" ? "Cloud storage" : "Remote computer", browse: d.shares.length > 0 }));
  const sending = new Map(xfer.liveIn().map((a) => [a.dev, a]));
  const sharing = new Set(devs.filter((x) => x.phone).map((x) => x.phone));  // phones sharing folders always make the map
  const shuttles = ((dv && dv.devices) || []).filter((d) => !d.host).sort((a, b) => (sending.has(b.id) - sending.has(a.id)) || (sharing.has(b.id) - sharing.has(a.id)) || b.last_seen - a.last_seen).slice(0, 8)
    .map((d) => { const pl = devs.find((x) => x.phone === d.id);
      return { id: "dev:" + d.id, name: d.name, on: !!(pl && pl.online) || now - d.last_seen < 600 || sending.has(d.id), seen: ago(d.last_seen),
        sending: sending.has(d.id) ? inStatusText(sending.get(d.id)) : "",
        link: pl ? pl.id : null, folders: pl ? (pl.shares.map((f) => f.name).join(", ") || "None chosen yet") : "", folders_on: !!(pl && pl.online) }; });
  const pods = ((dr && dr.drives) || []).filter((x) => x.connected && !x.ignored).map((x) => ({ id: "drv:" + x.id, name: x.name, parent: x.dev === "hub" ? null : x.dev,
    cap: x.total ? fmtSize(x.total) : "", free: x.free != null ? fmtSize(x.free) : "", share: x.share }));
  const phoneOf = new Map(shuttles.filter((x) => x.link).map((x) => [x.link, x.id]));
  const podIds = new Set(pods.map((p) => p.id)), planetIds = new Set(planets.map((p) => p.id).concat(stars.map((s) => s.id)));
  const place = (share) => {
    share = String(share || "");
    if (share.startsWith("@link:")) { const id = share.split(":")[1]; return planetIds.has(id) ? id : phoneOf.get(id) || "gate"; }
    const dm = share.match(/^@drive:([^:/]+)/); if (dm) return podIds.has("drv:" + dm[1]) ? "drv:" + dm[1] : "docks";
    return "gate";
  };
  const TRIG = { manual: "When you run it", schedule: "On a schedule", device: "When a computer comes online", drive: "When a drive is plugged in", folder: "When files are added", phone: "When the phone is home" };
  const reports = (pl && pl.reports) || [];
  const worms = ((pl && pl.pipelines) || []).map((p) => {
    const t = p.trigger || {}, src = (p.sources || [])[0] || {};
    let from = place(src.share);
    if (t.type === "phone" && t.dev && shuttles.some((x) => x.id === "dev:" + t.dev)) from = "dev:" + t.dev;
    if (t.type === "drive" && t.drive && podIds.has("drv:" + t.drive)) from = "drv:" + t.drive;
    const to = place((p.dest || {}).share);
    const rep = reports.filter((r) => r.pipeline === p.id).sort((a, b) => (b.t || 0) - (a.t || 0))[0];
    const status = p.paused || p.enabled === false ? "paused" : p.running ? "running" : rep && (rep.errors || rep.failed) ? "failed" : "idle";
    return { id: "pl:" + p.id, name: p.name || "Wormhole", from, to: to === from ? "gate" : to, status, when: TRIG[t.type] || "", rule: `${(p.action || "copy") === "move" ? "Moves" : "Copies"} ${src.share ? shareLabel(src.share) : "files"} to ${p.dest ? shareLabel(p.dest.share) : "a folder"}`,
      last: rep && rep.t ? ago(rep.t) : "" };
  });
  let disk = { pct: 0, usedText: "—", freeText: "—" };
  const hubSt = ((st && st.devices) || []).find((d) => d.dev === "hub");
  if (hubSt && hubSt.disks && hubSt.disks.length) {
    const dk = hubSt.disks.slice().sort((a, b) => (b.shares || []).length - (a.shares || []).length)[0];
    const used = dk.total - dk.free;
    disk = { pct: dk.total ? Math.round(used / dk.total * 100) : 0, usedText: `${fmtSize(used)} of ${fmtSize(dk.total)}`, freeText: fmtSize(dk.free) };
  }
  const log = ((act && act.events) || []).slice(0, 5).map((e) => ({ t: new Date(e.t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false }), msg: `${e.who_name || "Someone"} ${ACT_WORDS[e.do] || e.do}${e.on ? `: ${e.on}` : ""}` }));
  return { hub: { name: i.name, folders: (i.shares || []).length }, planets, shuttles, pods, stars, worms, disk, xfer: xfer.active(), scanning: false,
    incoming: xfer.liveIn().map((a) => ({ from: "dev:" + a.dev, rate: a.rate })),
    blocked: i.landing || 0, arrivals: i.inbox || 0, scanner: i.scanner, connection: i.connection, here: !!i.here, log };
}
async function refreshStarmap() {
  clearTimeout(smTimer);
  if (!state.sm || !state.sm.el.isConnected) return;
  try { state.sm.map.update(await smModel()); } catch (err) { console.error(err); }
  smTimer = setTimeout(refreshStarmap, 15000);
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-sm-show]")) { localSet("starmap", "1"); mountStarmap(); }
  if (e.target.closest("[data-sm-hide]")) { localSet("starmap", "0"); if (state.sm) { state.sm.map.destroy(); state.sm = null; } render(); }
});
// Away mode: this page is served by the laptop itself, not the hub.
function awayBanner() {
  const a = state.info && state.info.away;
  if (!a) return "";
  return `<div class="banner away">${ICONS.plane}<b>Away mode: connected to this laptop, not ${esc(a.hub)}</b>
    <p>Folders are read only except <b>${esc(a.share)}</b>. What you put there is virus-checked here, then copied to ${esc(a.hub)} the next time this laptop is home.${a.own_ca ? " This laptop uses its own certificate; set this phone up once to remove the browser warning." : ""}</p>
    ${a.own_ca ? `<a class="btn small" href="#/setup">Set up this device</a>` : navLink(a.share, "", `${ICONS.upload}Open ${esc(a.share)}`, "btn small")}</div>`;
}

function sorted(list) {
  const by = {
    date: (a, b) => b.mtime - a.mtime,
    name: (a, b) => NAME_CMP(a.name, b.name),
    size: (a, b) => b.size - a.size,
  }[state.sort];
  // Ties go by name, so a folder that updates live never shuffles files with the same date or size
  const byName = (a, b) => NAME_CMP(a.name, b.name);
  return [...list].sort((a, b) => by(a, b) || byName(a, b));
}

// Runs of the same day, in the order given: [{ day: "YYYY-MM-DD", label, from, to }]
// (to is exclusive). "Tue 3 June 2025"; this year's days leave the year out.
// (the two formatters are made once: one per day took 200 ms on 3,000 days)
let DAY_FMT = null;
function dayGroups(items) {
  const out = [], thisYear = new Date().getFullYear();
  if (!DAY_FMT) DAY_FMT = { wd: new Intl.DateTimeFormat(undefined, { weekday: "short" }), mo: new Intl.DateTimeFormat(undefined, { month: "long" }) };
  items.forEach((f, i) => {
    const d = new Date((f.mtime || 0) * 1000);
    const day = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const last = out[out.length - 1];
    if (last && last.day === day) { last.to = i + 1; return; }
    const label = `${DAY_FMT.wd.format(d)} ${d.getDate()} ${DAY_FMT.mo.format(d)}${d.getFullYear() === thisYear ? "" : " " + d.getFullYear()}`;
    out.push({ day, label, from: i, to: i + 1 });
  });
  return out;
}
const dayHead = (g) => `<h3 class="day-head" data-day="${g.day}">${esc(g.label)}</h3>`;

// Every file or folder shown on screen carries where it lives (share + rel),
// so folder views and search results work the same way.
function decorate(e, share, parent) {
  e.share = share;
  e.rel = joinPath(parent, e.name);
  e.key = share + "\u241f" + e.rel;  // a character no name uses (and that survives an HTML attribute)
  return e;
}
function shown(key) { return state.shown.get(key); }

function renderFolder(liveUpdate = false) {
  const remote = isRemote(state.share), w = writable(state.share);
  $("#uploadFab").hidden = !w;
  $("#uploadBtn").hidden = !w;
  $("#newFolderBtn").hidden = !w;
  delete $("#folderStats").dataset.base;
  document.querySelectorAll("#sortGroup button").forEach((b) => b.classList.toggle("on", b.dataset.sort === state.sort));
  document.querySelectorAll("#viewSeg button").forEach((b) => b.classList.toggle("on", b.dataset.view === state.view));
  syncGroupDays();
  state.entries.forEach((e) => decorate(e, state.share, state.path));
  const dev = deviceOf(state.share);
  const shownHere = ffFilter(state.entries);
  const band = ffBand();  // photos in this folder that look like the filter's words
  renderListing(shownHere, {
    empty: ffind.q ? emptyState(ICONS.search, "Nothing here matches", `No name in this folder has “${esc(ffind.q.trim())}” in it.`,
      `<button class="btn" data-ff-clear>Clear the filter</button><button class="btn" data-ff-everywhere>${ICONS.search}Search everywhere</button>`) : emptyState(ICONS.folder, "This folder is empty", w ? "Drag files here from your computer, or upload from this device." : "Nothing is shared in this folder yet.",
      w ? `<button class="btn primary" data-act="upload">${ICONS.upload}Upload files</button><button class="btn" data-act="mkdir">${ICONS.folderPlus}New folder</button>` : ""),
    header: awayBanner() + pcHeader() + limitNote() + band + ffNote(shownHere.length, state.entries.length) + (remote && dev ? `<p class="remote-note hue-${dev.hue}">${chip(dev)}<span>${dev.kind === "cloud" ? `In Google Drive, <b>${esc(dev.name)}</b>` : `On <b>${esc(dev.name)}</b>`} · <b class="access ${w ? "rw" : "ro"}">${w ? "Read-write" : `${ICONS.lock}Read only`}</b>. ${dev.kind === "cloud" ? (w
      ? `Files you open are fetched from Google by ${esc(state.info.name)}. Files you add here go to Google; deleted ones go to Drive's trash.`
      : `Files you open are fetched from Google by ${esc(state.info.name)}. Nothing changes in your Drive.`) : w
      ? "You can add, rename, move and delete files here. Files sent here are virus-checked on the hub first."
      : "You can view, save and copy these files. Nothing is copied to the hub unless you choose Copy to…"}</span></p>` : "") });
  if (band) { SBAND.ents.forEach((x) => state.shown.set(x.key, x)); tlSoon(); }
  updateFolderTotal();
  if (liveUpdate) return;
  loadPresence();
  // Coming back to a folder puts you back where you were scrolled,
  // and nothing more. Before, it picked the last file you had opened there,
  // opened it in the side panel and scrolled to it, every visit, forever.
  // Only "Show in folder" (a search result, the viewer) points at a file now.
  const place = state.share + "|" + state.path;
  const rv = state.reveal && state.reveal.place === place ? state.entries.find((e) => e.name === state.reveal.name) : null;
  state.reveal = null;
  if (rv) scrollToEntry(rv, true);
  else if (folderScroll.has(place)) { scrollTo(0, folderScroll.get(place)); vwPaint(); }
  folderScroll.ready = place;
}
addEventListener("scroll", () => {
  if (!folderScroll.ready || folderScroll.ready !== state.share + "|" + state.path || parseHash().page) return;
  folderScroll.set(folderScroll.ready, scrollY);
  if (folderScroll.size > 300) folderScroll.delete(folderScroll.keys().next().value);
}, { passive: true });
// Old builds kept "the last file opened" per folder in this browser for good: tidy that away.
try { Object.keys(localStorage).filter((k) => k.startsWith("fh.pos:")).forEach((k) => localStorage.removeItem(k)); } catch {}

// Thumbnails this page has already shown. A tile drawn again (a big
// folder scrolling, a live update, coming back to the folder) shows its
// picture at once from the browser's cache, with no placeholder pulse and
// no fade-in, so scrolling doesn't look like everything is reloading.
/* ------------------------------------------------------------ Filter this folder */

function ffNorm(s) { return String(s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase(); }
function ffFilter(list) {
  const words = ffNorm(ffind.q).split(/\s+/).filter(Boolean);
  if (!words.length) return list;
  return list.filter((e) => { const n = ffNorm(e.name); return words.every((w) => n.includes(w)); });
}
function ffNote(n, of) {
  if (!ffind.q.trim()) return "";
  return `<p class="ffind-note">${ICONS.search}<span><b class="num">${n.toLocaleString()}</b> of <span class="num">${of.toLocaleString()}</span> in this folder match “${esc(ffind.q.trim())}”</span>
    <button class="btn ghost small" data-ff-clear>Clear</button><button class="btn ghost small" data-ff-everywhere>Search everywhere</button></p>`;
}
function ffApply() {
  const { share, path, page } = parseHash();
  if (page || !share || !state.entries || share !== state.share || path !== state.path) return;
  ffSmart();
  $("#folderFind").classList.toggle("has", !!ffind.q);
  liveReuse(() => renderFolder(true));
  scrollTo(0, 0);
  const n = ffFilter(state.entries).length;
  const say = $("#liveSay");
  if (say) say.textContent = ffind.q.trim() ? `${n} match${n === 1 ? "" : "es"}` : "Filter cleared";
}
// With smart search on, the folder's filter also asks the hub for
// photos in this folder (and the ones in it) that look like its words.
const FBAND = { key: "", r: null, seq: 0, t: 0 };
function ffKey() { return state.share + "␟" + state.path + "␟" + ffind.q.trim(); }
function ffBand() { return FBAND.r && FBAND.key === ffKey() && ffind.q.trim() ? smartBand(FBAND.r) : ""; }
async function ffSmart(all = false) {
  clearTimeout(FBAND.t);
  const q = ffind.q.trim(), key = ffKey();
  if (!all && FBAND.key !== key) SBAND.all = false;
  if (!q || !state.info || !state.info.smart) { FBAND.key = key; FBAND.r = null; return; }
  if (!all && FBAND.key === key && FBAND.r) return;
  const share = state.share, path = state.path;
  FBAND.t = setTimeout(async () => {
    const seq = ++FBAND.seq;
    let r; try { r = await searchApi({ q, smart_only: true, within: { share, path }, smart_limit: SBAND.all ? 500 : 50 }); } catch { return; }
    if (seq !== FBAND.seq || key !== ffKey()) return;
    FBAND.key = key; FBAND.r = r && r.smart ? r : null;
    const h = parseHash();
    if (!h.page && h.share === share && h.path === path && state.entries) liveReuse(() => renderFolder(true));
  }, all ? 0 : 350);
}
function ffSet(q) {
  ffind.q = q;
  if ($("#ffInput").value !== q) $("#ffInput").value = q;
  ffApply();
}
$("#ffInput").addEventListener("input", (e) => {
  clearTimeout(ffind.t);
  const q = e.target.value;
  ffind.t = setTimeout(() => { ffind.q = q; ffApply(); }, state.entries && state.entries.length > 3000 ? 160 : 60);
});
$("#ffInput").addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    e.preventDefault(); e.stopPropagation();
    if (e.target.value) ffSet(""); else e.target.blur();
  } else if (e.key === "Enter" || e.key === "ArrowDown") {
    // to the first match, for the arrow keys and Enter
    e.preventDefault();
    const first = $("#main").querySelector("[data-key]");
    if (first) { setCur(first.dataset.key, { focus: true }); }
  }
});
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-ff-clear]")) { ffSet(""); $("#ffInput").focus(); }
  else if (e.target.closest("[data-ff-everywhere]")) { const q = ffind.q.trim(); ffSet(""); openSearch(q); }
});
$(".ffind-kbd").textContent = MOD.trim() + (IS_MAC ? "" : " ") + "F";
function ffFocus() { const i = $("#ffInput"); if (!i || $("#toolbar").hidden) return false; i.focus(); i.select(); return true; }

/* ------------------------------------------------------------ Thumbnails in batches */

// Folders of many photos: thumbnails come a screenful per request (POST
// /api/thumbs) instead of one request each (a browser asks a server only six
// at a time, so 10,000 small requests queue up). The first pass asks for
// "fast": photos with a small preview built in (most cameras and phones)
// show that at once, slightly soft, and the sharp 400 px one replaces it a
// moment later. The next screen or two in the direction you're scrolling is
// fetched ahead. Pictures are kept here as blob: URLs (most recently used,
// up to TL.max), so scrolling back is instant; they stay in this tab only.
const TL = { lru: new Map(), max: matchMedia("(hover: none)").matches ? 1200 : 3000, pending: new Set(), nopic: new Set(),
  inflight: 0, t: 0, lastY: 0, dir: 1, dead: false };
// A video as a picture: its poster frame (made by a browser, kept on
// the hub) once there is one, else the video icon. Never the hub's thumbnail
// address: the hub can't read video, so that was a broken image.
function posterHtml(f, cls) {
  const tl = tlFor(f);
  return tl && tl.url ? `<img class="${cls}-img" alt="" src="${tl.url}">` : `<span class="${cls}-kind">${ICONS.video}</span>`;
}
function tlOn() { return !TL.dead && !!(state.info && state.info.thumbs) && !!window.fetch && !!window.Blob; }
function tlFor(f) {
  if (!tlOn() || !f.id || isRemote(f.share) || (f.kind !== "image" && f.kind !== "video")) return null;
  const key = f.id + (state.rot.has(f.id) ? "~" + state.rot.get(f.id) : "");
  const hit = TL.lru.get(key);
  if (hit) { TL.lru.delete(key); TL.lru.set(key, hit); }  // most recently used last
  return { key, url: hit ? hit.url : "", q: hit ? hit.q : "" };
}
function tlPut(key, url, q) {
  const old = TL.lru.get(key);
  TL.lru.delete(key);
  TL.lru.set(key, { url, q });
  if (old && old.url !== url) setTimeout(() => URL.revokeObjectURL(old.url), 4000);
  while (TL.lru.size > TL.max) {
    const [k, v] = TL.lru.entries().next().value;
    TL.lru.delete(k);
    if (!document.querySelector(`#main img[data-tk="${CSS.escape(k)}"]`)) URL.revokeObjectURL(v.url);
  }
}
function tlSoon() { if (tlOn() && !TL.t) TL.t = setTimeout(() => { TL.t = 0; tlRun(); }, 16); }
// What to fetch next: what's on screen first, then the next screens ahead
// (in the direction of scrolling), then sharper copies of soft ones on screen.
function tlWanted() {
  const vh = innerHeight, seen = new Set(), now = [], ahead = [], sharpen = [];
  for (const im of $("#main").querySelectorAll("img[data-tk]")) {
    const k = im.dataset.tk;
    if (seen.has(k)) continue;
    seen.add(k);
    if (TL.nopic.has(k)) continue;  // a video with no poster yet: the poster maker has it
    const r = im.getBoundingClientRect();
    if (!r.width && !r.height) continue;
    const onScreen = r.bottom > 0 && r.top < vh, near = r.bottom > -vh * 2 && r.top < vh * 3;
    const hit = TL.lru.get(k);
    if (!hit) { if (onScreen) now.push(k); else if (near) ahead.push(k); }
    else if (hit.q === "e" && r.bottom > -vh * 0.5 && r.top < vh * 1.5) sharpen.push(k);
  }
  if (TL.dir < 0) ahead.reverse();
  // big folders draw only what's near the screen: look ahead in the list itself
  if (VW) {
    for (const x of VW.secs) {
      if (!x.el.isConnected || x.to < 0) continue;
      const rows = Math.ceil((vh * 2) / x.rowH);
      const from = TL.dir > 0 ? x.to : Math.max(0, x.from - rows), to = TL.dir > 0 ? Math.min(x.rows, x.to + rows) : x.from;
      const list = x.items.slice(from * x.cols, to * x.cols);
      if (TL.dir < 0) list.reverse();
      for (const f of list) {
        const t = tlFor(f);
        if (t && !t.url && !seen.has(t.key) && !TL.nopic.has(t.key)) { seen.add(t.key); ahead.push(t.key); }
      }
    }
  }
  return { now, ahead, sharpen };
}
async function tlRun() {
  if (!tlOn() || TL.inflight >= 2 || document.hidden) return;
  const { now, ahead, sharpen } = tlWanted();
  const free = (list) => list.filter((k) => !TL.pending.has(k));
  let ids = free(now), fast = true;
  if (!ids.length) ids = free(ahead);
  if (!ids.length) { ids = free(sharpen); fast = false; }
  if (!ids.length) return;
  ids = ids.slice(0, fast ? 60 : 30);
  ids.forEach((k) => TL.pending.add(k));
  TL.inflight++;
  let ok = false;
  try {
    const res = await fetch("/api/thumbs", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Stargate": "1" }, body: JSON.stringify({ ids: ids.map((k) => k.split("~")[0]), fast }) });
    if (res.status === 404 || res.status === 405) { TL.dead = true; tlFallback(); return; }  // an older hub: one address per picture, as before
    if (!res.ok) throw new Error(res.statusText);
    const buf = await res.arrayBuffer();
    const n = new DataView(buf).getUint32(0);
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
    let at = 4 + n;
    const byId = new Map(ids.map((k) => [k.split("~")[0], k]));
    for (const it of head.items) {
      const key = byId.get(it.id), part = new Uint8Array(buf, at, it.len);
      at += it.len;
      if (!key) continue;
      const had = TL.lru.get(key);
      if (had && had.q !== "e" && it.kind === "e") continue;
      const url = URL.createObjectURL(new Blob([part], { type: "image/jpeg" }));
      tlPut(key, url, it.kind);
      tlShow(key, url, it.kind);
    }
    for (const id of head.nopic || []) { const key = byId.get(id); if (key) TL.nopic.add(key); }
    if ((head.nopic || []).length) pmSoon();
    for (const id of head.other || []) {
      // not one the hub can do this way (or it couldn't make it): the usual address
      const key = byId.get(id);
      if (key) for (const im of $("#main").querySelectorAll(`img[data-tk="${CSS.escape(key)}"]`)) { im.removeAttribute("data-tk"); im.src = "/t/" + key.replace("~", "?r="); }
    }
    ok = true;
  } catch { /* the hub is busy or away for a moment */ }
  finally {
    ids.forEach((k) => TL.pending.delete(k));
    TL.inflight--;
  }
  if (ok) tlSoon(); else setTimeout(tlSoon, 2000);
}
function tlShow(key, url, q) {
  for (const im of $("#main").querySelectorAll(`img[data-tk="${CSS.escape(key)}"]`)) {
    if (!im.getAttribute("src")) { im.src = url; im.classList.toggle("lo", q === "e"); continue; }
    // the sharper copy: swapped in once it's decoded, so the picture never blanks
    const pre = new Image();
    pre.src = url;
    pre.decode().then(() => { if (im.dataset.tk === key && im.isConnected) { im.src = url; im.classList.toggle("lo", q === "e"); } }).catch(() => {});
  }
}
// "Preparing previews": the hub makes every thumbnail of a big folder
// in the background (the ones you look at first); this says how far it is.
function prepStart(share, path, th, pending) {
  clearTimeout(prep.t);
  prep.place = share + "|" + path;
  prepPaint(th, true);
  // The hub counts after answering, so ask once soon if it's counting
  if (pending && (!th || th.done < th.total) && (state.media || []).some((m) => m.kind === "image")) prep.t = setTimeout(() => prepPoll(share, path, true), 800);
  else if (th && th.total - th.done > 0) prep.t = setTimeout(() => prepPoll(share, path), 2500);
}
async function prepPoll(share, path, first) {
  if (prep.place !== share + "|" + path || state.share !== share || state.path !== path || parseHash().page) return prepPaint(null);
  if (document.hidden) { prep.t = setTimeout(() => prepPoll(share, path), 5000); return; }
  let th = null;
  try { th = (await api(`/api/thumbs/progress?share=${encodeURIComponent(share)}&path=${encodeURIComponent(path)}`)).thumbs; } catch { /* try again */ }
  if (prep.place !== share + "|" + path) return;
  prepPaint(th, first);
  if (th && th.done < th.total) prep.t = setTimeout(() => prepPoll(share, path), 2500);
  else if (th) prep.t = setTimeout(() => prepPaint(null), 2500);
  else if (first) prep.t = setTimeout(() => prepPoll(share, path, true), 1500);
}
function prepPaint(th, first) {
  const el = $("#thumbPrep");
  if (!el) return;
  const left = th ? th.total - th.done : 0;
  // only worth saying in folders where it takes a while
  if (!th || (first && left < 60) || (!left && el.hidden)) { el.hidden = true; return; }
  el.hidden = false;
  const p = th.total ? th.done / th.total : 1;
  el.innerHTML = left ? `${arc(p, 16, "prep-arc")}<span>Making previews <b class="num">${th.done.toLocaleString()}</b> / <span class="num">${th.total.toLocaleString()}</span></span>`
    : `${ICONS.check || ""}<span>Previews ready</span>`;
  el.classList.toggle("done", !left);
  el.title = left ? "Stargate is making a small picture of every photo here, in the background, so the folder opens with all of them ready next time. The ones on screen come first." : "";
}
/* Video posters. The hub can't read video (FFmpeg was removed on
   purpose), but the browser can: for videos on screen without a poster, a
   hidden player loads just enough of the file to show a frame a second in
   (or a tenth of the way in, for short clips), draws it to a canvas, and the
   picture is used on the tile. On the owner's devices it's also sent to the
   hub, which keeps it with the thumbnails, so every device has it next time.
   Four at a time (two on phones), 12 s each at most; a video the browser
   can't play (HEVC in some browsers) keeps its icon. */
const PM = { busy: 0, max: matchMedia("(hover: none)").matches ? 2 : 4, failed: new Set(), t: 0 };
function pmSoon() { if (!PM.t) PM.t = setTimeout(() => { PM.t = 0; pmRun(); }, 60); }
function pmNext() {
  const vh = innerHeight;
  let best = null, bestTop = Infinity;
  for (const im of $("#main").querySelectorAll("img[data-tk]")) {
    const k = im.dataset.tk;
    if (!TL.nopic.has(k) || PM.failed.has(k) || TL.pending.has("pm:" + k) || TL.lru.has(k)) continue;
    const r = im.getBoundingClientRect();
    if (!(r.bottom > 0 && r.top < vh) || !r.width) continue;
    if (r.top < bestTop) { best = k; bestTop = r.top; }
  }
  return best;
}
function pmRun() {
  while (PM.busy < PM.max && !document.hidden) {
    const k = pmNext();
    if (!k) return;
    PM.busy++;
    TL.pending.add("pm:" + k);
    pmMake(k).catch(() => PM.failed.add(k)).finally(() => { PM.busy--; TL.pending.delete("pm:" + k); pmSoon(); });
  }
}
function pmMake(key) {
  return new Promise((resolve, reject) => {
    const v = document.createElement("video");
    v.muted = true; v.playsInline = true; v.preload = "metadata";
    let done = false;
    const end = (err) => {
      if (done) return;
      done = true; clearTimeout(timer);
      v.removeAttribute("src"); v.load();  // stop fetching the video
      err ? reject(err) : resolve();
    };
    const timer = setTimeout(() => end(new Error("slow")), 12000);
    v.addEventListener("error", () => end(new Error("can't play")));
    v.addEventListener("loadedmetadata", () => {
      const d = isFinite(v.duration) ? v.duration : 0;
      v.currentTime = d > 10 ? 1 : d * 0.1;
    });
    let retried = false;
    const draw = () => {
      if (done) return;
      if (!v.videoWidth) return end(new Error("no picture"));
      const sc = Math.min(1, 400 / Math.max(v.videoWidth, v.videoHeight));
      const c = document.createElement("canvas");
      c.width = Math.round(v.videoWidth * sc); c.height = Math.round(v.videoHeight * sc);
      const g = c.getContext("2d");
      try { g.drawImage(v, 0, 0, c.width, c.height); } catch (e) { return end(e); }
      // a black frame (a fade-in, or the frame not painted yet): try once further in
      let dark = true;
      try {
        const px = g.getImageData(0, 0, c.width, c.height).data;
        for (let i = 0; i < px.length; i += 4 * 97) if (px[i] > 16 || px[i + 1] > 16 || px[i + 2] > 16) { dark = false; break; }
      } catch { dark = false; }
      if (dark && !retried) {
        retried = true;
        const d = isFinite(v.duration) ? v.duration : 0;
        v.currentTime = Math.min(d * 0.5, Math.max(3, v.currentTime + 1));
        return;
      }
      c.toBlob((blob) => {
        if (!blob) return end(new Error("no picture"));
        const url = URL.createObjectURL(blob);
        TL.nopic.delete(key);
        tlPut(key, url, "t");
        tlShow(key, url, "t");
        if (!isView()) {
          fetch("/api/thumbs/poster", { method: "PUT", credentials: "same-origin", body: blob,
            headers: { "X-Stargate": "1", "X-Id": key.split("~")[0], "Content-Type": "image/jpeg" } }).catch(() => {});
        }
        end();
      }, "image/jpeg", 0.8);
    };
    // after a seek, wait for the frame to be ready before drawing it
    v.addEventListener("seeked", () => setTimeout(draw, 120));
    v.src = "/f/" + key.split("~")[0];
  });
}
addEventListener("scroll", pmSoon, { passive: true });

function tlFallback() {
  for (const im of $("#main").querySelectorAll("img[data-tk]")) { const k = im.dataset.tk; im.removeAttribute("data-tk"); im.loading = "lazy"; im.src = "/t/" + k.replace("~", "?r="); }
}
addEventListener("scroll", () => {
  const y = scrollY;
  if (y !== TL.lastY) TL.dir = y > TL.lastY ? 1 : -1;
  TL.lastY = y;
  tlSoon();
}, { passive: true });
addEventListener("resize", tlSoon);
document.addEventListener("visibilitychange", tlSoon);

const thumbOk = new Set();
function tileHtml(m, idx) {
  const tl = tlFor(m);
  const src = m.kind === "video" ? "" : tl ? tl.url : thumbUrl(m), seen = tl ? !!tl.url : src && thumbOk.has(src);
  // A video tile is a picture (its poster frame) once there is one,
  // never a <video> element: those each fetched part of the video as the
  // folder opened, holding up every thumbnail behind them.
  const inner = m.kind === "video" && tl
    ? `<span class="vph" aria-hidden="true">${ICONS.video}</span><img decoding="async" alt="${esc(m.name)}" data-tk="${esc(tl.key)}"${tl.url ? ` src="${tl.url}" class="ok"` : ""}><span class="badge">▶ VIDEO</span>`
    : m.kind === "video"
    ? `<video src="${fileUrl(m)}#t=0.5" preload="metadata" muted playsinline></video><span class="badge">▶ VIDEO</span>`
    : tl ? `<img decoding="async" alt="${esc(m.name)}" data-tk="${esc(tl.key)}"${tl.url ? ` src="${tl.url}" class="ok${tl.q === "e" ? " lo" : ""}"` : ""}>`
    : `<img loading="${seen || idx < 24 ? "eager" : "lazy"}" decoding="async" alt="${esc(m.name)}" src="${src}"${seen ? ` class="ok"` : ""}>`;
  return `<button class="tile${m.kind === "video" || seen ? " loaded" : ""}${m.kind === "video" ? " vid" : ""}${itemCls(m)}" data-idx="${idx}" data-key="${esc(m.key)}" data-id="${esc(m.id || "")}" draggable="true" aria-label="${esc(m.name)}">${inner}<span class="also"></span><span class="cap">${esc(m.name)} · ${fmtSize(m.size)}</span><span class="check"></span></button>`;
}
// In grid view folders and other files are tiles too (before, only
// photos and videos changed with the Grid/List switch, so it looked broken
// in any folder without pictures).
function iconTileHtml(f) {
  const icon = f.dir ? ICONS.folder : ICONS[KIND_ICON[kindOf(f.name)]] || ICONS.file;
  const sub = f.dir ? dirSizeText(f) : fmtSize(f.size);
  return `<button class="tile icon-tile loaded${f.dir ? " dir" : ""}${itemCls(f)}" data-key="${esc(f.key)}" data-id="${esc(f.id || "")}"${f.dir ? ` data-drop-share="${esc(f.share)}" data-drop-path="${esc(f.rel)}"` : ""} draggable="true" aria-label="${esc(f.name)}"${f.dir ? ` title="${esc(f.name)}"` : ""}>
    <span class="it-icon">${icon}</span><span class="it-name">${esc(f.name)}</span><span class="it-sub num" data-size-of="${esc(f.key)}">${sub}</span><span class="also"></span><span class="check"></span></button>`;
}
function itemCls(f) { return (state.selected.has(f.key) ? " sel" : "") + (state.cur === f.key ? " cur" : "") + (live.fresh.has(f.key) ? " live-" + live.fresh.get(f.key) : ""); }
const EXT_KIND = {};
for (const [k, exts] of Object.entries({ photo: "jpg jpeg png gif webp bmp avif heic heif tif tiff dng svg", video: "mp4 mov webm m4v mkv avi", audio: "mp3 wav flac m4a aac ogg opus",
  pdf: "pdf", doc: "doc docx odt rtf txt md pages", sheet: "xls xlsx ods csv numbers tsv", slides: "ppt pptx odp key", archive: "zip 7z rar tar gz tgz iso dmg",
  code: "py js ts html htm css json xml c cpp h java cs go rs sh bat ps1 sql yml yaml toml ini log" })) exts.split(" ").forEach((x) => { EXT_KIND[x] = k; });
function kindOf(name) { const m = /\.([^.]+)$/.exec(name); return (m && EXT_KIND[m[1].toLowerCase()]) || "other"; }
function rowHtml(f, where, idx) {
  const thumb = f.dir ? `<span class="thumb">${ICONS.folder}</span>`
    : tlFor(f) ? (() => { const tl = tlFor(f); return `<span class="thumb${f.kind === "video" ? " vthumb" : ""}">${f.kind === "video" ? ICONS.video : ""}<img decoding="async" alt="" data-tk="${esc(tl.key)}"${tl.url ? ` src="${tl.url}" class="ok${tl.q === "e" ? " lo" : ""}"` : ""}></span>`; })()
    : f.kind === "image" ? `<span class="thumb"><img loading="${thumbOk.has(thumbUrl(f)) ? "eager" : "lazy"}" decoding="async" alt="" src="${thumbUrl(f)}"></span>`
    : `<span class="thumb">${f.kind === "video" ? ICONS.video : ICONS[KIND_ICON[kindOf(f.name)]] || ICONS.file}</span>`;
  const drop = f.dir ? ` data-drop-share="${esc(f.share)}" data-drop-path="${esc(f.rel)}"` : "";
  const attr = (idx === undefined ? "" : `data-idx="${idx}" `) + `data-key="${esc(f.key)}" data-id="${esc(f.id || "")}"${drop} draggable="true"`;
  const size = f.dir ? `<span class="meta num col-size" data-size-of="${esc(f.key)}">${dirSizeText(f)}</span>` : `<span class="meta num col-size">${fmtSize(f.size)}</span>`;
  return `<button class="row${f.dir ? " dir" : ""}${itemCls(f)}" ${attr}>${thumb}<span class="nm">${esc(f.name)}${where(f)}</span><span class="also"></span>${size}<span class="meta num col-date">${f.mtime ? fmtDate(f.mtime) : ""}</span></button>`;
}

// Table header with sortable columns (shadcn data table).
function listHead() {
  const b = (key, label) => {
    const on = state.sort === key;
    return `<button data-sort-col="${key}" class="${on ? "on" : ""}" aria-sort="${on ? (key === "name" ? "ascending" : "descending") : "none"}">${label}${on ? (key === "name" ? ICONS.sortUp : ICONS.sortDown) : ICONS.sort}</button>`;
  };
  return `<div class="list-head"><span class="nm">${b("name", "Name")}</span><span class="col-size">${b("size", "Size")}</span><span class="col-date">${b("date", "Modified")}</span></div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-sort-col]");
  if (!b) return;
  state.sort = b.dataset.sortCol; localSet("sort", state.sort); renderFolder();
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("#main [data-act='upload'], #main [data-act='mkdir']");
  if (b) runAction(b.dataset.act, []);
});

// Once per folder per few minutes: an upload is taking a limited folder past 90 %.
const limitWarned = new Map();
function limitWarn(w) {
  const k = w.share + "|" + w.path;
  if (Date.now() - (limitWarned.get(k) || 0) < 5 * 60000) return;
  limitWarned.set(k, Date.now());
  toast(`“${w.path ? w.path.split("/").pop() : folderName(w.share)}” is nearly full`, { type: "info", desc: `${fmtSize(w.used)} of its ${fmtSize(w.bytes)} limit after this upload.` });
}
// A folder close to (or at) its size limit says so above its files.
function limitNote() {
  const warnAt = (state.storage && state.storage.warn_at) || 0.9;
  const l = (state.limits || []).filter((x) => x.pct >= warnAt).sort((a, b) => b.pct - a.pct)[0];
  if (!l) return "";
  const where = l.path ? l.path.split("/").pop() : folderName(l.share);
  return `<div class="limit-note${l.pct >= 1 ? " bad" : ""}">${ICONS.gauge}<span><b>“${esc(where)}” is ${l.pct >= 1 ? "full" : Math.floor(l.pct * 100) + "% full"}</b>: ${fmtSize(l.used)} of its ${fmtSize(l.bytes)} limit.${l.pct >= 1 ? " New files are refused until there's room." : ""}</span>
    <button class="btn small" data-st-open="${esc(l.share)}" data-path="${esc(l.path)}">Storage</button></div>`;
}
function renderListing(entries, opts = {}) {
  state.shown = new Map(entries.map((e) => [e.key, e]));
  const dirs = entries.filter((e) => e.dir).sort(state.sort === "size" ? (a, b) => (dirTotal(b) - dirTotal(a)) : (a, b) => NAME_CMP_CASE(a.name, b.name));
  const media = opts.keepOrder ? entries.filter((e) => e.kind === "image" || e.kind === "video")
    : sorted(entries.filter((e) => e.kind === "image" || e.kind === "video"));
  const files = opts.keepOrder ? entries.filter((e) => e.kind === "file") : sorted(entries.filter((e) => e.kind === "file"));
  state.media = media;
  if (state.cur && !state.shown.has(state.cur)) state.cur = null;
  const where = (e) => opts.showWhere ? `<span class="where">${esc(joinPath(shareLabel(e.share), e.rel.split("/").slice(0, -1).join("/")))}</span>` : "";
  let html = opts.header || "";
  const list = state.view === "list" || opts.showWhere;
  const nv = media.filter((m) => m.kind === "video").length;
  const counts = [dirs.length && `<span class="num">${dirs.length.toLocaleString()}</span> folder${dirs.length === 1 ? "" : "s"}`,
    media.length - nv && `<span class="num">${(media.length - nv).toLocaleString()}</span> photo${media.length - nv === 1 ? "" : "s"}`,
    nv && `<span class="num">${nv.toLocaleString()}</span> video${nv === 1 ? "" : "s"}`,
    files.length && `<span class="num">${files.length.toLocaleString()}</span> file${files.length === 1 ? "" : "s"}`].filter(Boolean).join(" · ");
  const total = dirs.length + media.length + files.length;
  VW = null;
  if (total > VW_MIN) return renderWindowed(html, { dirs, media, files, list, where, counts, nv, total, opts });
  if (list && (dirs.length || media.length || files.length)) {
    // One table: folders first (with what's inside them added up), then everything else.
    html += `<h2 class="section-title">${counts}</h2>` + listHead() + `<div class="rows">`
      + dirs.map((d) => rowHtml(d, where)).join("")
      + media.map((m, idx) => rowHtml(m, where, idx)).join("")
      + files.map((f) => rowHtml(f, where)).join("") + `</div>`;
  } else if (!list) {
    if (dirs.length) html += `<h2 class="section-title"><span class="num">${dirs.length}</span> folder${dirs.length === 1 ? "" : "s"}</h2><div class="grid icon-grid dir-grid">${dirs.map(iconTileHtml).join("")}</div>`;
  }
  if (!list && dateStream(opts)) {
    // Sorted by date, photos, videos and other files are one newest-first stream (under day headings when on)
    const { stream, cls, render } = streamOf(media, files);
    if (stream.length) html += `<h2 class="section-title">${streamTitle(media.length - nv, nv, files.length)}</h2>`
      + (groupDaysOn()
        ? dayGroups(stream).map((g, k) => dayHead(g) + `<div class="${cls} day-grid"${k ? "" : ` id="grid"`}>${stream.slice(g.from, g.to).map(render).join("")}</div>`).join("")
        : `<div class="${cls}" id="grid">${stream.map(render).join("")}</div>`);
  } else if (!list) {
    if (media.length) html += `<h2 class="section-title"><span class="num">${media.length - nv}</span> photo${media.length - nv === 1 ? "" : "s"}${nv ? ` · <span class="num">${nv}</span> video${nv === 1 ? "" : "s"}` : ""}</h2>`
      + (groupDaysOn() && !opts.showWhere && !opts.keepOrder
        ? dayGroups(media).map((g, k) => dayHead(g) + `<div class="grid day-grid"${k ? "" : ` id="grid"`}>${media.slice(g.from, g.to).map((m, j) => tileHtml(m, g.from + j)).join("")}</div>`).join("")
        : `<div class="grid" id="grid">${media.map(tileHtml).join("")}</div>`);
    if (files.length) html += `<h2 class="section-title"><span class="num">${files.length}</span> file${files.length === 1 ? "" : "s"}</h2><div class="grid icon-grid">${files.map(iconTileHtml).join("")}</div>`;
  }
  if (!dirs.length && !media.length && !files.length) html += opts.empty || emptyState(ICONS.folder, "Nothing here");
  $("#main").innerHTML = html;
  if (dirs.length && !opts.showWhere) loadDirSizes(dirs);
  paintPeek();
  refocusItem();
  tlSoon();
}
// In grid view sorted by date, every file joins the photos' date order
function dateStream(opts) { return state.sort === "date" && !opts.showWhere && !opts.keepOrder; }
function streamOf(media, files) {
  const idx = new Map(media.map((m, i) => [m, i]));
  const stream = files.length && media.length ? sorted([...media, ...files]) : media.length ? media : files;
  return { stream, cls: media.length ? "grid mixed" : "grid icon-grid",
    render: (f) => idx.has(f) ? tileHtml(f, idx.get(f)) : iconTileHtml(f) };
}
function streamTitle(np, nv, nf) {
  return [np && `<span class="num">${np.toLocaleString()}</span> photo${np === 1 ? "" : "s"}`, nv && `<span class="num">${nv.toLocaleString()}</span> video${nv === 1 ? "" : "s"}`,
    nf && `<span class="num">${nf.toLocaleString()}</span> file${nf === 1 ? "" : "s"}`].filter(Boolean).join(" · ");
}
function refocusItem() {
  if (!state.focusKey || topLayer()) return;
  const el = VW ? vwReveal(state.focusKey) : $("#main").querySelector(`[data-key="${CSS.escape(state.focusKey)}"]`);
  if (el) el.focus({ preventScroll: true });
}

/* ------------------------------------------------------------ Big folders */

// Over VW_MIN entries only the rows near the screen are in the page; the
// rest is empty space of the right height, so the scroll bar stays honest.
// Selection, the current item and keyboard moves work on the whole list
// (state.selected holds keys, not elements), across the edge of what's drawn.
// Over VW_LIST_AT entries the folder opens as a list, and says so.
const VW_MIN = 400, VW_LIST_AT = 20000, VW_OVER_PX = 200;
let VW = null;
const gridAnyway = new Set();
function renderWindowed(html, a) {
  const { dirs, media, files, where, counts, nv, total, opts } = a;
  const place = state.share + "|" + state.path;
  let list = a.list;
  const forced = !list && total > VW_LIST_AT && !gridAnyway.has(place);
  if (forced) list = true;
  const secs = [];
  const mediaIdx = new Map(media.map((m, i) => [m, i]));
  if (forced) html += `<p class="vw-note">${ICONS.info}<span>${total.toLocaleString()} items, so this folder opens as a list (a grid this size is slow on most devices). Everything is here: scroll, search or sort as usual.</span><button class="btn small" data-vw-grid>Show as grid anyway</button></p>`;
  if (list) {
    html += `<h2 class="section-title">${counts}</h2>` + listHead() + `<div class="rows vwin" data-vw="0"><div class="vw-in"></div></div>`;
    secs.push({ items: [...dirs, ...media, ...files], render: (f) => rowHtml(f, where, mediaIdx.get(f)), grid: false });
  } else {
    const sec = (items, title, cls, render) => {
      if (!items.length) return;
      html += `<h2 class="section-title">${title}</h2><div class="vwin" data-vw="${secs.length}"><div class="vw-in ${cls}"></div></div>`;
      secs.push({ items, render, grid: true });
    };
    sec(dirs, `<span class="num">${dirs.length.toLocaleString()}</span> folder${dirs.length === 1 ? "" : "s"}`, "grid icon-grid dir-grid", iconTileHtml);
    if (dateStream(opts) && (media.length || files.length)) {
      // One date-ordered stream of every file, as outside big folders
      const { stream, cls, render } = streamOf(media, files);
      html += `<h2 class="section-title">${streamTitle(media.length - nv, nv, files.length)}</h2>`;
      if (groupDaysOn()) {
        const first = secs.length;
        for (const g of dayGroups(stream)) {
          html += dayHead(g) + `<div class="vwin" data-vw="${secs.length}"><div class="vw-in ${cls} day-grid"></div></div>`;
          secs.push({ items: stream.slice(g.from, g.to), render, grid: true, same: secs.length === first ? undefined : first });
        }
      } else {
        html += `<div class="vwin" data-vw="${secs.length}"><div class="vw-in ${cls}"></div></div>`;
        secs.push({ items: stream, render, grid: true });
      }
      $("#main").innerHTML = html;
      return vwStart(secs, place);
    }
    const mediaTitle = `<span class="num">${(media.length - nv).toLocaleString()}</span> photo${media.length - nv === 1 ? "" : "s"}${nv ? ` · <span class="num">${nv.toLocaleString()}</span> video${nv === 1 ? "" : "s"}` : ""}`;
    const renderMedia = (m) => tileHtml(m, mediaIdx.get(m));
    if (media.length && groupDaysOn() && !opts.showWhere && !opts.keepOrder) {
      // One windowed section per day, under its heading; all measured from the first
      html += `<h2 class="section-title">${mediaTitle}</h2>`;
      const first = secs.length;
      for (const g of dayGroups(media)) {
        html += dayHead(g) + `<div class="vwin" data-vw="${secs.length}"><div class="vw-in grid day-grid"></div></div>`;
        secs.push({ items: media.slice(g.from, g.to), render: renderMedia, grid: true, same: secs.length === first ? undefined : first });
      }
    } else sec(media, mediaTitle, "grid", renderMedia);
    sec(files, `<span class="num">${files.length.toLocaleString()}</span> file${files.length === 1 ? "" : "s"}`, "grid icon-grid", iconTileHtml);
  }
  $("#main").innerHTML = html;
  vwStart(secs, place);
}
function vwStart(secs, place) {
  VW = { secs, order: secs.flatMap((x) => x.items.map((f) => f.key)), pos: new Map(), place, drawn: new Set() };
  // one pass for every section (by day, a folder can have thousands)
  const els = $("#main").querySelectorAll("[data-vw]");
  secs.forEach((x, i) => {
    x.el = els[i];
    x.inner = x.el.firstElementChild;
    x.items.forEach((f, j) => VW.pos.set(f.key, [i, j]));
    x.from = x.to = -1;
  });
  vwMeasure();
  vwPaint();
  paintPeek();
  refocusItem();
  tlSoon();
}
// Row height and columns, from one real row (so it follows the theme, the
// tile size and the window width).
function vwMeasure() {
  if (!VW) return;
  for (const x of VW.secs) {
    if (x.same !== undefined) {  // a day after the first: same grid, same row height (one layout, not one per day)
      const m = VW.secs[x.same];
      x.cols = m.cols; x.rowH = m.rowH; x.inner.textContent = "";
      x.rows = Math.ceil(x.items.length / x.cols);
      x.el.style.height = Math.round(x.rows * x.rowH) + "px";
      x.from = x.to = -1;
      continue;
    }
    x.inner.innerHTML = x.items.slice(0, 1).map(x.render).join("");
    const one = x.inner.firstElementChild;
    if (one) one.classList.remove("live-in", "live-ch");  // measure it at rest, not mid-animation
    if (x.grid) {
      const cs = getComputedStyle(x.inner);
      x.cols = Math.max(1, cs.gridTemplateColumns.split(" ").filter(Boolean).length);
      x.rowH = (one ? one.getBoundingClientRect().height : 160) + (parseFloat(cs.rowGap) || 0);
    } else {
      x.cols = 1;
      x.rowH = one ? one.getBoundingClientRect().height : 49;
    }
    x.inner.textContent = "";  // drawn again by vwPaint if it's near the screen
    x.rows = Math.ceil(x.items.length / x.cols);
    x.el.style.height = Math.round(x.rows * x.rowH) + "px";
    x.from = x.to = -1;
  }
  // Where each section starts, from the first (read once, after every
  // height is set): scrolling then looks only at the sections near the screen
  VW.drawn = new Set();
  const top0 = VW.secs[0].el.getBoundingClientRect().top;
  for (const x of VW.secs) { x.rel = x.el.getBoundingClientRect().top - top0; x.h = x.rows * x.rowH; }
}
function vwPaint() {
  if (!VW) return;
  const h = innerHeight, secs = VW.secs;
  if (!secs[0].el.isConnected || !secs[secs.length - 1].el.isConnected) { VW = null; return; }
  if (secs[0].rel === undefined) vwMeasure();
  const top0 = secs[0].el.getBoundingClientRect().top;
  const seen = [], now = new Set();
  // the first section that reaches the screen (less what's drawn above it)
  let lo = 0, hi = secs.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1, x = secs[mid];
    if (top0 + x.rel + x.h + VW_OVER_PX < 0) lo = mid + 1; else hi = mid;
  }
  const paint = (x, from, to) => {
    if (from !== x.from || to !== x.to) {
      x.from = from; x.to = to;
      vwFill(x, x.items.slice(from * x.cols, to * x.cols));
      x.inner.style.transform = `translateY(${Math.round(from * x.rowH)}px)`;
    }
  };
  for (let i = lo; i < secs.length; i++) {
    const x = secs[i], top = top0 + x.rel;
    if (top - VW_OVER_PX > h) break;
    const over = Math.max(1, Math.round(VW_OVER_PX / x.rowH));
    let from = Math.floor(-top / x.rowH) - over, to = Math.ceil((h - top) / x.rowH) + over;
    from = Math.max(0, Math.min(x.rows, from)); to = Math.max(from, Math.min(x.rows, to));
    paint(x, from, to);
    if (to > from) now.add(i);
    for (let j = from * x.cols; j < Math.min(x.items.length, to * x.cols); j++) if (x.items[j].dir) seen.push(x.items[j]);
  }
  // sections that scrolled away are emptied
  for (const i of VW.drawn) if (!now.has(i)) paint(secs[i], 0, 0);
  VW.drawn = now;
  clearTimeout(vwSizesT);
  if (seen.length) vwSizesT = setTimeout(() => loadDirSizes(seen), 120);
}
// Scrolling a big folder used to replace every drawn tile each time a
// row came into view, so every picture on screen was made again (blank, then
// fading in): the "thumbnails keep reloading" look. Now tiles still in view
// stay exactly as they are (the same elements, pictures already decoded) and
// only rows coming in are added, rows going out removed.
function vwFill(x, items) {
  const had = new Map();
  for (const el of x.inner.children) if (el.dataset.key) had.set(el.dataset.key, el);
  const fresh = items.filter((f) => !had.has(f.key) || live.fresh.has(f.key));
  const made = new Map();
  if (fresh.length) {
    const tpl = document.createElement("template");
    tpl.innerHTML = fresh.map(x.render).join("");
    for (const el of tpl.content.children) made.set(el.dataset.key, el);
  }
  const focused = document.activeElement;
  const nodes = items.map((f) => {
    const el = made.get(f.key) || had.get(f.key);
    if (el && !made.has(f.key)) { el.classList.toggle("sel", state.selected.has(f.key)); el.classList.toggle("cur", state.cur === f.key); }
    return el;
  }).filter(Boolean);
  // move as little as possible: keep the nodes that are already in order
  let i = 0;
  for (const el of nodes) {
    const at = x.inner.children[i];
    if (at !== el) x.inner.insertBefore(el, at || null);
    i++;
  }
  while (x.inner.children.length > nodes.length) x.inner.lastElementChild.remove();
  if (focused && focused !== document.activeElement && focused.isConnected) focused.focus({ preventScroll: true });
  tlSoon();
}
let vwSizesT = null, vwRaf = 0;
function vwSoon() { if (VW && !vwRaf) vwRaf = requestAnimationFrame(() => { vwRaf = 0; vwPaint(); }); }
addEventListener("scroll", vwSoon, { passive: true });
addEventListener("resize", () => { if (vwLive()) { vwMeasure(); vwPaint(); } });
// The file area also narrows without the window changing size: the
// preview panel opening, the sidebar folding. The columns then changed but
// the drawn rows kept the old count, so a section ran over the next one.
// Measure again whenever #main's width changes.
// And the file you were looking at stays where it was on screen (the
// column count changes, so the same scroll position would show other files).
const keepPlace = { key: null, top: 0, raf: 0, w: 0 };
function notePlace(el) {
  // not while the width is changing: that's what's being kept across
  if (keepPlace.w && Math.round($("#main").getBoundingClientRect().width) !== keepPlace.w) return;
  // the selected file if it's on screen, else the first one showing
  const cur = !el && state.cur && $("#main").querySelector(`[data-key="${CSS.escape(state.cur)}"]`);
  const on = cur && cur.getBoundingClientRect().bottom > 90 && cur.getBoundingClientRect().top < innerHeight;
  // the file already kept, while it's still near the top (so a width change and back returns to the same file, not its row's first)
  const kept = !el && !on && keepPlace.key && $("#main").querySelector(`[data-key="${CSS.escape(keepPlace.key)}"]`);
  const still = kept && kept.getBoundingClientRect().bottom > 90 && kept.getBoundingClientRect().top < innerHeight / 2;
  const t = el || (on ? cur : still ? kept : [...$("#main").querySelectorAll(".tile[data-key], .row[data-key]")].find((x) => x.getBoundingClientRect().bottom > 90));
  if (t) { keepPlace.key = t.dataset.key; keepPlace.top = t.getBoundingClientRect().top; }
}
// The folder window is kept only while its sections are on the page; one
// left behind by another page would measure (and scroll) against nothing
function vwLive() {
  if (VW && !VW.secs.every((x) => x.el.isConnected)) VW = null;
  return VW;
}
function placeTop(key) {
  const at = vwLive() && VW.pos.get(key);
  if (at) { const x = VW.secs[at[0]]; return x.el.getBoundingClientRect().top + Math.floor(at[1] / x.cols) * x.rowH; }
  const el = $("#main").querySelector(`[data-key="${CSS.escape(key)}"]`);
  return el ? el.getBoundingClientRect().top : null;
}
function restorePlace() {
  if (!keepPlace.key) return;
  const top = placeTop(keepPlace.key);
  if (top != null && Math.abs(top - keepPlace.top) >= 1) scrollBy(0, top - keepPlace.top);
}
addEventListener("scroll", () => { if (!keepPlace.raf) keepPlace.raf = requestAnimationFrame(() => { keepPlace.raf = 0; notePlace(); }); }, { passive: true });
$("#main").addEventListener("pointerdown", (e) => { const t = e.target.closest(".tile[data-key], .row[data-key]"); if (t) notePlace(t); }, true);
if (window.ResizeObserver) {
  let vwW = 0;
  new ResizeObserver((es) => {
    const w = Math.round(es[es.length - 1].contentRect.width);
    if (w === vwW) return;
    const first = !vwW;
    vwW = w;
    keepPlace.w = Math.round($("#main").getBoundingClientRect().width);
    if (first) return;
    // the Timeline keeps its own place (tlinePaint lays it out again for the new width)
    if (parseHash().page === "timeline") return tlinePaint();
    // at once, before the next frame is drawn: no jump to see
    if (vwLive()) vwMeasure();
    restorePlace();
    if (VW) vwPaint();
  }).observe($("#main"));
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-vw-grid]") || !VW) return;
  gridAnyway.add(VW.place);
  if (state.view !== "grid") { state.view = "grid"; localSet("view", "grid"); }
  renderFolder();
});
// Make sure an entry is drawn (scrolling to it if need be); returns its element.
function vwReveal(key) {
  const at = VW && VW.pos.get(key);
  if (!at) return null;
  const x = VW.secs[at[0]], row = Math.floor(at[1] / x.cols);
  const top = x.el.getBoundingClientRect().top + row * x.rowH;
  const bar = 72, pad = 12;
  if (top < bar) scrollBy(0, top - bar - pad);
  else if (top + x.rowH > innerHeight) scrollBy(0, top + x.rowH - innerHeight + pad);
  vwPaint();
  return $("#main").querySelector(`[data-key="${CSS.escape(key)}"]`);
}
// Every entry in the order shown, drawn or not.
function orderedKeys() { return VW && VW.secs.every((x) => x.el.isConnected) ? VW.order : allItemEls().map((x) => x.dataset.key); }
// Selected/current marks on what's drawn, after the selection changed.
function paintMarks() { allItemEls().forEach((x) => { x.classList.toggle("sel", state.selected.has(x.dataset.key)); x.classList.toggle("cur", state.cur === x.dataset.key); }); }

// Image load/error don't bubble, so listen in the capture phase (no inline handlers: the CSP forbids them).
$("#main").addEventListener("load", (e) => {
  if (e.target.tagName !== "IMG") return;
  e.target.classList.add("ok");
  if (thumbOk.size > 50000) thumbOk.clear();
  thumbOk.add(e.target.getAttribute("src"));
  const t = e.target.closest(".tile");
  if (t) t.classList.add("loaded");
}, true);
$("#main").addEventListener("error", (e) => {
  const img = e.target;
  if (img.tagName !== "IMG" || !img.closest(".tile")) return;
  img.closest(".tile").classList.add("loaded");
  const span = document.createElement("span");
  span.className = "fallback"; span.textContent = img.alt;
  img.replaceWith(span);
}, true);

// Like a desktop file manager. With a mouse, one click selects an item
// and shows it in the preview panel on the side; a double click (or Enter)
// opens it. On a touch screen a tap still opens straight away. Clicking empty
// space clears the selection (and ends select mode).
let lastPointer = "mouse";
document.addEventListener("pointerdown", (e) => { lastPointer = e.pointerType || "mouse"; }, true);
function tapOpens() { return lastPointer === "touch" || lastPointer === "pen" || matchMedia("(hover: none)").matches; }
function entryList() { return orderedKeys().map(shown).filter(Boolean); }
function openEntry(f) {
  if (!f) return;
  if (f.dir) return go(f.share, f.rel);
  if (f.offline || f.online === false) return toast(`${f.device || "That computer"} is offline`, { type: "info" });
  if (parseHash().page === "timeline" && f.day && tlineOpen(f)) return;
  if (f.band) return openViewer(Math.max(0, SBAND.list.indexOf(f)), SBAND.list);  // through the band's photos
  const i = state.media.indexOf(f);
  if (i >= 0) return openViewer(i);
  openFile(f, entryList().filter((x) => !x.dir));
}
function setCur(key, opts = {}) {
  state.cur = key || null;
  $("#main").querySelectorAll(".cur").forEach((x) => x.classList.remove("cur"));
  let el = key && $("#main").querySelector(`[data-key="${CSS.escape(key)}"]`);
  if (key && opts.scroll && VW) el = vwReveal(key);
  if (el) {
    el.classList.add("cur");
    if (opts.scroll) el.scrollIntoView({ block: "nearest" });
    if (opts.focus) el.focus({ preventScroll: true });
  }
  paintPeek();
}
$("#main").addEventListener("click", (e) => {
  const el = itemEl(e.target);
  if (!el) return;
  const f = shown(el.dataset.key);
  if (!f) return;
  if (el.tagName === "A") e.preventDefault();
  if (state.selecting) return toggleSel(el, f.key);
  if (tapOpens()) return openEntry(f);
  if (e.detail > 1 && Date.now() - lastClick.t < 800 && shown(lastClick.key)) return;  // the second click of a double click
  lastClick = { key: f.key, t: Date.now() };
  setCur(f.key);
});
// The first click of a double click can open the panel, which moves the
// files sideways; the second click then lands on a neighbour. Open the one
// that was clicked first.
let lastClick = { key: null, t: 0 };
$("#main").addEventListener("dblclick", (e) => {
  const el = itemEl(e.target);
  if (!el || state.selecting) return;
  const f = (Date.now() - lastClick.t < 800 && shown(lastClick.key)) || shown(el.dataset.key);
  if (!f) return;
  e.preventDefault();
  window.getSelection && window.getSelection().removeAllRanges();
  openEntry(f);
});
// Empty space: anywhere in the page around the files that isn't a control.
function isFreeSpace(t) {
  if (!t || !t.closest || !t.closest(".pane")) return false;
  if (t.closest("[data-key], a, button, input, textarea, select, label, summary, .topbar, .select-bar, .ctx, .menu, .peek, .dock, .banner, .limit-note, .remote-note, .empty, .setup, video, audio")) return false;
  return true;
}
document.addEventListener("click", (e) => {
  if (!state.share || parseHash().page || anyModal() || e.button !== 0) return;
  if (e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (!isFreeSpace(e.target)) return;
  if (state.selecting) { exitSelect(); allItemEls().forEach((x) => x.classList.remove("sel")); }
  if (state.cur) setCur(null);
});

/* ------------------------------------------------------------ preview panel */

// The panel beside the files: what's selected, a preview, what's inside a
// folder (sizes added up), and the usual actions. Wide screens only.
let peekSeq = 0, peekF = null;
// On a window at least PANEL_WIDE wide the panel stays: a summary of
// what's on screen when nothing is selected, the file when one is, the
// selection when there are several. The files beside it never change width.
// "Hide" tucks it into a 28 px edge. Narrower windows keep the old way: it
// shows while a file is selected, in folders.
const PANEL_WIDE = 1100;
function peekOn() { return !!state.cur && !!state.share && !parseHash().page && matchMedia("(min-width: 861px)").matches && localGet("peek") !== "0"; }
function panelPlace() { const { share, page } = parseHash(); return page === "timeline" || page === "search" ? page : share && !page ? "folder" : null; }
function panelWide() { return innerWidth >= PANEL_WIDE && localGet("peek") !== "0" && !!panelPlace(); }
function closePeek() { setCur(null); }
function paintPeek() {
  const box = $("#peek");
  const wide = panelWide(), tucked = wide && localGet("panelHidden") === "1";
  document.body.classList.toggle("panel-steady", wide && !tucked);
  document.body.classList.toggle("panel-tucked", tucked);
  const one = state.selecting && state.selected.size === 1 ? shown([...state.selected][0]) : null;
  const f = (state.cur ? shown(state.cur) : null) || one;
  let mode = state.selecting && state.selected.size > 1 ? "many" : f ? "one" : "summary";
  if (!wide) mode = "one";
  const on = wide || (peekOn() && !!f);
  box.hidden = !on;
  box.dataset.mode = !on ? "" : tucked ? "tucked" : mode;
  document.body.classList.toggle("peek-open", on && !wide);
  peekF = on && mode === "one" ? f : null;
  if (!on) { box.innerHTML = ""; return; }
  if (tucked) { box.innerHTML = `<button class="icon-btn small" data-peek="show" aria-label="Show the panel" data-tip="Show the panel" data-tip-side="left">${ICONS.sidebar}</button>`; return; }
  const hide = wide ? `<button class="icon-btn small" data-peek="hide" aria-label="Hide the panel" data-tip="Hide the panel">${ICONS.sidebar}</button>` : "";
  if (mode === "summary") { box.innerHTML = peekSummaryHtml(hide); return; }
  if (mode === "many") { box.innerHTML = peekManyHtml(hide); return; }
  const seq = ++peekSeq;
  const k = f.dir ? "folder" : kindOf(f.name);
  const w = writable(f.share);
  const media = f.kind === "image" ? `<img class="peek-img" alt="" src="${previewUrl(f)}">`
    // The video's poster (a picture), never the video itself: selecting
    // a video shouldn't start downloading it. Clicking it opens the viewer.
    : f.kind === "video" ? `<button type="button" class="peek-poster" data-peek-open aria-label="Play ${esc(f.name)}">${posterHtml(f, "peek")}<span class="badge">▶ VIDEO</span></button>`
    : `<div class="peek-icon">${f.dir ? ICONS.folder : ICONS[KIND_ICON[k]] || ICONS.file}</div>`;
  const facts = f.dir
    ? `<dt>Size</dt><dd class="num" data-size-of="${esc(f.key)}">${dirSizeText(f, true)}</dd><dt>Inside</dt><dd data-count-of="${esc(f.key)}">${dirCountText(f)}</dd>`
    : `<dt>Size</dt><dd class="num">${fmtSize(f.size)}</dd><dt>Kind</dt><dd>${esc(KIND_LABEL[k] ? KIND_LABEL[k].replace(/s$/, "") : "File")}</dd>`;
  box.innerHTML = `<div class="peek-head"><strong title="${esc(f.name)}">${esc(f.name)}</strong>
      <button class="icon-btn small" data-peek="close" aria-label="${wide ? "Clear the selection" : "Close the preview"}" data-tip="${wide ? "Clear" : "Close"}">${ICONS.x}</button>${hide}</div>
    <div class="peek-media">${media}</div>
    <div class="peek-text" hidden></div>
    <dl class="peek-facts">${facts}${f.mtime ? `<dt>Modified</dt><dd>${esc(new Date(f.mtime * 1000).toLocaleString())}</dd>` : ""}
      <dt>Where</dt><dd>${esc(joinPath(shareLabel(f.share), (f.rel || "").split("/").slice(0, -1).join("/")))}</dd></dl>
    <div class="peek-acts">
      <button class="btn primary" data-peek="open">${f.dir ? ICONS.folder + "Open folder" : ICONS.open + "Open"}</button>
      ${!f.dir && isEditable(f) && w && !isView() ? `<button class="btn" data-peek="edit">${ICONS.pencil}Edit</button>` : ""}
      ${!f.dir ? `<button class="btn" data-peek="save">${ICONS.save}Save</button>` : `<button class="btn" data-peek="zip">${ICONS.archive}Save as ZIP</button>`}
      <button class="btn" data-peek="copy-to">${ICONS.copyTo}Copy to…</button>
      ${w && !isView() ? `<button class="btn" data-peek="rename">${ICONS.pencil}Rename</button><button class="btn danger" data-peek="delete">${ICONS.trash}Delete</button>` : ""}
      ${!f.dir ? `<button class="btn ghost" data-peek="info">${ICONS.info}All details</button>` : ""}
    </div>
    <p class="hint peek-hint">Double-click to open · Enter opens · arrow keys move</p>`;
  if (!f.dir && ["code", "doc"].includes(k) && isEditable(f)) {
    api("/v/" + encodeURIComponent(f.id)).then((v) => {
      if (seq !== peekSeq || !v || v.kind !== "text") return;
      const t = box.querySelector(".peek-text");
      t.hidden = false;
      t.textContent = v.text.split("\n").slice(0, 40).join("\n").slice(0, 4000);
      box.querySelector(".peek-media").hidden = true;
    }).catch(() => {});
  }
  if (f.dir) loadDirSizes([f], true);
}
function peekDay(t) { return new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }); }
function peekRange(a, b) { return !a ? "" : peekDay(a) === peekDay(b) ? peekDay(a) : `${peekDay(a)} – ${peekDay(b)}`; }
function peekCounts(list) {
  const n = (k) => list.filter(k).length, dirs = n((e) => e.dir), vids = n((e) => e.kind === "video"), pics = n((e) => e.kind === "image"), files = list.length - dirs - vids - pics;
  const p = (c, w) => c ? `${c.toLocaleString()} ${w}${c === 1 ? "" : "s"}` : "";
  return [p(pics, "photo"), p(vids, "video"), p(files, "file"), p(dirs, "folder")].filter(Boolean).join(" · ") || "Nothing";
}
function peekSummaryHtml(hide) {
  const place = panelPlace(), head = (t) => `<div class="peek-head"><strong>${esc(t)}</strong>${hide}</div>`;
  const tip = `<p class="hint peek-hint">Click a file to see it here · Ctrl+click to pick several</p>`;
  if (place === "timeline") {
    return head("Timeline") + `<dl class="peek-facts"><dt>Files</dt><dd class="num">${(TLINE.total || 0).toLocaleString()} ${TLINE.kind === "media" ? "photos and videos" : "files"}</dd>
      <dt>In view</dt><dd data-tl-range>${esc(tlineRange())}</dd></dl>` + tip;
  }
  if (place === "search") {
    const t = S.last ? S.last.total || 0 : 0;
    return head("Search") + `<dl class="peek-facts"><dt>Found</dt><dd class="num">${t.toLocaleString()} result${t === 1 ? "" : "s"}</dd></dl>` + tip;
  }
  const list = state.entries || [], files = list.filter((e) => !e.dir);
  const times = files.map((e) => e.mtime).filter(Boolean);
  const dev = deviceOf(state.share);
  return head(state.path ? state.path.split("/").pop() : folderName(state.share))
    + `<dl class="peek-facts"><dt>On</dt><dd>${esc(dev ? dev.name : "")}</dd><dt>Holds</dt><dd>${peekCounts(list)}</dd>
      <dt>Size</dt><dd class="num">${fmtSize(files.reduce((s, e) => s + (e.size || 0), 0))}</dd>
      ${times.length ? `<dt>Dates</dt><dd>${esc(peekRange(Math.min(...times), Math.max(...times)))}</dd>` : ""}</dl>` + tip;
}
// the days of the Timeline's rows on screen
function tlineRange() {
  const top = scrollY, bot = scrollY + innerHeight, seen = TLINE.secs.filter((x) => x.top < bot && x.top + Math.ceil(x.n / (TLINE.cols || 1)) * TLINE.rowH > top);
  if (!seen.length) return "";
  const t = (d) => { const [y, m, dd] = d.split("-").map(Number); return new Date(y, m - 1, dd).getTime() / 1000; };
  return peekRange(t(seen[seen.length - 1].day), t(seen[0].day));
}
const PEEK_SEL = ["selDownload", "selShare", "selSend", "selCopy", "selMove", "selZip", "selFav", "selAlbum", "selDelete"];
function peekManyHtml(hide) {
  const sel = selectedEntries(), files = sel.filter((e) => !e.dir);
  const cell = (x) => `<span class="pm-cell" title="${esc(x.name)}">${x.kind === "image" && x.online !== false ? `<img alt="" loading="lazy" src="${thumbUrl(x)}">`
    : x.kind === "video" ? posterHtml(x, "pm") : x.dir ? ICONS.folder : ICONS[KIND_ICON[kindOf(x.name)]] || ICONS.file}</span>`;
  return `<div class="peek-head"><strong>${sel.length.toLocaleString()} selected</strong>
      <button class="icon-btn small" data-peek="clear" aria-label="Clear the selection" data-tip="Clear">${ICONS.x}</button>${hide}</div>
    <div class="peek-many-grid">${sel.slice(0, 12).map(cell).join("")}</div>
    <dl class="peek-facts"><dt>Holds</dt><dd>${peekCounts(sel)}</dd><dt>Size</dt><dd class="num">${fmtSize(files.reduce((s, e) => s + (e.size || 0), 0))}${sel.some((e) => e.dir) ? " + folders" : ""}</dd></dl>
    <div class="peek-acts">${PEEK_SEL.filter((id) => !$("#" + id).hidden).map((id) => `<button class="btn${id === "selDelete" ? " danger" : ""}" data-peek-sel="${id}">${$("#" + id).innerHTML}</button>`).join("")}</div>`;
}
$("#peek").addEventListener("click", (e) => {
  const s = e.target.closest("[data-peek-sel]");
  if (s) return $("#" + s.dataset.peekSel).click();
  const b = e.target.closest("[data-peek]");
  if (!b) return;
  const f = peekF;
  const act = b.dataset.peek;
  if (act === "hide" || act === "show") { localSet("panelHidden", act === "hide" ? "1" : "0"); return paintPeek(); }
  if (act === "clear") { exitSelect(); allItemEls().forEach((x) => x.classList.remove("sel")); return setCur(null); }
  if (act === "close") { if (state.selecting) { exitSelect(); allItemEls().forEach((x) => x.classList.remove("sel")); } return closePeek(); }
  if (!f) return;
  if (act === "open") return openEntry(f);
  if (act === "edit") return openEditor(f);
  runAction(act, [f]);
});
let peekRaf = 0;
window.addEventListener("resize", () => { if (!peekRaf) peekRaf = requestAnimationFrame(() => { peekRaf = 0; paintPeek(); }); });

/* ------------------------------------------------------------ folder sizes */

// What a folder holds, everything inside it added up (sub-folders too). The
// computer holding the folder works it out in the background and keeps it
// for a few minutes; the numbers fill in when they're ready.
const dirSizes = new Map();   // key -> {bytes, files, dirs, partial} | "busy"
function dirTotal(f) { const v = dirSizes.get(f.key); return v && v !== "busy" ? v.bytes : -1; }
function dirSizeText(f, long) {
  const v = dirSizes.get(f.key);
  if (!v || v === "busy") return long ? "Counting…" : "…";
  if (v.unknown) return "—";
  // A whole drive on This PC shows how full the disk is (no walking it)
  if (v.disk) return long ? `${fmtSize(v.bytes)} used of ${fmtSize(v.total)}` : `${fmtSize(v.bytes)} used`;
  // While it's still counting, what's been found so far
  if (v.partial) return long ? `Counting… ${fmtSize(v.bytes)} so far` : `${fmtSize(v.bytes)} so far`;
  return fmtSize(v.bytes);
}
function dirCountText(f) {
  const v = dirSizes.get(f.key);
  if (!v || v === "busy") return "…";
  if (v.unknown) return "—";
  if (v.disk) return `${fmtSize(Math.max(0, v.total - v.bytes))} free`;
  return `${v.files.toLocaleString()} file${v.files === 1 ? "" : "s"} · ${v.dirs.toLocaleString()} folder${v.dirs === 1 ? "" : "s"}${v.partial ? " (still counting)" : ""}`;
}
let sizeTimer = null;
async function loadDirSizes(dirs, fresh) {
  const want = dirs.filter((d) => fresh || !dirSizes.has(d.key) || dirSizes.get(d.key).partial);
  if (!want.length) return;
  const byPlace = new Map();
  want.forEach((d) => {
    const parent = (d.rel || "").split("/").slice(0, -1).join("/");
    const k = d.share + "\u241f" + parent;
    if (!byPlace.has(k)) byPlace.set(k, { share: d.share, path: parent, names: [] });
    byPlace.get(k).names.push(d.name);
  });
  let again = false;
  for (const p of byPlace.values()) {
    let r;
    try { r = await postJSON("/api/dirsize", { share: p.share, path: p.path, names: p.names.slice(0, 400) }); }
    catch { p.names.forEach((n) => dirSizes.set(p.share + "\u241f" + joinPath(p.path, n), { unknown: true })); continue; }
    for (const [n, v] of Object.entries(r.sizes || {})) {
      const key = p.share + "\u241f" + joinPath(p.path, n);
      dirSizes.set(key, v || { unknown: true });
      if (v && v.partial) again = true;
    }
    if (r.busy) again = true;
  }
  document.querySelectorAll("[data-size-of]").forEach((el) => {
    const f = shown(el.dataset.sizeOf);
    if (f) el.textContent = dirSizeText(f, el.tagName === "DD");
  });
  document.querySelectorAll("[data-count-of]").forEach((el) => { const f = shown(el.dataset.countOf); if (f) el.textContent = dirCountText(f); });
  updateFolderTotal();
  clearTimeout(sizeTimer);
  // Ask again for the ones still counting (only those: a folder of thousands
  // of folders doesn't ask for all of them every time).
  if (again) sizeTimer = setTimeout(() => { const ds = [...state.shown.values()].filter((x) => x.dir && (!dirSizes.has(x.key) || dirSizes.get(x.key).partial || dirSizes.get(x.key) === "busy")).slice(0, 400); if (ds.length) loadDirSizes(ds, true); }, 1500);
}
// The header's "N files · size" counts everything below this folder.
function updateFolderTotal() {
  const el = $("#folderStats");
  if (!el || !state.share || parseHash().page) return;
  const ents = [...state.shown.values()];
  const dirs = ents.filter((x) => x.dir);
  let bytes = ents.filter((x) => !x.dir).reduce((n, x) => n + (x.size || 0), 0), files = ents.filter((x) => !x.dir).length, partial = false;
  for (const d of dirs) {
    const v = dirSizes.get(d.key);
    if (!v || v === "busy" || v.unknown) { partial = true; continue; }
    bytes += v.bytes; files += v.files; partial = partial || v.partial;
  }
  el.textContent = `${partial ? "≥ " : ""}${files.toLocaleString()} file${files === 1 ? "" : "s"} · ${partial ? "≥ " : ""}${fmtSize(bytes)}${dirs.length ? " in all" : ""}`;
}

/* ------------------------------------------------------------ menu */

$("#menuBtn").addEventListener("click", (e) => { e.stopPropagation(); $("#menu").hidden = !$("#menu").hidden; });
document.addEventListener("click", (e) => { if (!e.target.closest("#menu")) $("#menu").hidden = true; });
$("#backBtn").addEventListener("click", () => {
  if (!state.share || !state.path) return go(null);
  go(state.share, state.path.split("/").slice(0, -1).join("/"));
});
document.querySelectorAll("#sortGroup button").forEach((b) => b.addEventListener("click", () => {
  state.sort = b.dataset.sort; localSet("sort", state.sort); $("#menu").hidden = true; renderFolder();
}));
$("#pairBtn").addEventListener("click", () => { location.hash = "#/add-device"; });
$("#devicesBtn").addEventListener("click", () => { location.hash = "#/devices"; });
$("#driveBtn").addEventListener("click", () => { location.hash = "#/drive"; });
$("#landingBtn").addEventListener("click", () => { location.hash = "#/landing"; });
$("#setupBtn").addEventListener("click", () => { location.hash = "#/setup"; });
$("#certBtn").addEventListener("click", () => { location.hash = "#/certificate"; });
$("#clipBtn").addEventListener("click", () => { $("#menu").hidden = true; openClipboard(); });

/* ------------------------------------------------------------ shared clipboard (portals) */

// Copy on one device, paste on another. The hub keeps the last few items in
// memory only (never on disk), for a day. It is a page of its own
// (Menu, the sidebar, Ctrl+Shift+V) and a slim bar on the Starmap home page,
// so pasting something for your other devices is one step from the front page.
function openClipboard() { location.hash = "#/portals"; }
function clipItemHtml(i, compact, fresh) {
  const body = i.kind === "text" ? `<pre class="clip-text">${esc(compact && i.text.length > 220 ? i.text.slice(0, 220) + "…" : i.text)}</pre>` : `<img class="clip-img" alt="Image from ${esc(i.from)}" src="/api/clip/img/${esc(i.id)}">`;
  return `<div class="clip-item${fresh ? " is-new" : ""}" data-id="${esc(i.id)}">
    <div class="clip-meta"><p class="placard clip-from">From ${esc(i.from)} · ${ago(i.at)}</p><span class="grow"></span>
      <button type="button" class="btn small" data-clip-copy="${esc(i.id)}">${ICONS.copyTo}Copy</button>
      <button type="button" class="btn small ghost icon" data-clip-del="${esc(i.id)}" aria-label="Remove">${ICONS.trash}</button></div>${body}</div>`;
}
// Builds the portal into `root` and keeps it live (a long poll on the hub)
// for as long as alive() says so. compact: the home page's bar.
// The portal itself, drawn as a gate. A ring with nine chevrons
// round an event horizon. Sending locks the chevrons in turn, the gate opens
// and the message flies through; something arriving makes it flash.
function portalGate(size) {
  // Small sizes get a simple mark instead: one clean ring,
  // three chevrons and a soft core. The same classes, so sending and
  // arriving still light it up.
  if (size < 80) {
    const chev = [0, 120, 240].map((r) => `<path class="pg-chev" transform="rotate(${r} 12 12)" d="M9.6 1.2 L12 4.3 L14.4 1.2Z"/>`).join("");
    return `<span class="pg pg-sm pg-mark" aria-hidden="true"><svg viewBox="0 0 24 24" width="${size}" height="${size}">` +
      `<circle class="pg-ring" cx="12" cy="12" r="9"/><circle class="pg-core" cx="12" cy="12" r="5.6"/><g class="pg-chevs">${chev}</g></svg></span>`;
  }
  let chev = "", ticks = "";
  for (let i = 0; i < 9; i++) chev += `<path class="pg-chev" transform="rotate(${i * 40} 50 50)" d="M43.5 2.5 L50 10.5 L56.5 2.5 L53 2.5 L50 6.2 L47 2.5Z"/>`;
  for (let i = 0; i < 36; i++) if (i % 4) ticks += `<line transform="rotate(${i * 10} 50 50)" x1="50" y1="5.5" x2="50" y2="9.5"/>`;
  return `<span class="pg${size < 80 ? " pg-sm" : ""}" aria-hidden="true"><span class="pg-horizon"></span>` +
    `<svg viewBox="0 0 100 100" width="${size}" height="${size}"><circle class="pg-track" cx="50" cy="50" r="42.5"/><g class="pg-ticks">${ticks}</g>` +
    `<g class="pg-swirl"><circle cx="50" cy="50" r="29" pathLength="100" stroke-dasharray="22 78"/><circle cx="50" cy="50" r="21" pathLength="100" stroke-dasharray="14 86" stroke-dashoffset="50"/><circle cx="50" cy="50" r="13" pathLength="100" stroke-dasharray="10 90" stroke-dashoffset="20"/></g>` +
    `<g class="pg-chevs">${chev}</g></svg></span>`;
}
function portalQuiet() { return matchMedia("(prefers-reduced-motion: reduce)").matches; }
// Sending: the chevrons lock in, the gate opens, a little card of what you sent flies in.
function portalSend(root, from, label) {
  const gate = root.querySelector(".pg");
  if (!gate) return;
  clearTimeout(gate._t1); clearTimeout(gate._t2);
  gate.classList.remove("is-open", "is-arrive");
  gate.classList.add("is-dialing");
  const quiet = portalQuiet();
  if (!quiet && from && gate.animate) {
    const a = from.getBoundingClientRect(), g = gate.getBoundingClientRect();
    const fly = document.createElement("div");
    fly.className = "portal-fly";
    fly.textContent = label;
    document.body.appendChild(fly);
    const fw = Math.min(260, a.width - 16);
    fly.style.width = fw + "px";
    fly.style.left = a.left + 8 + "px";
    fly.style.top = a.top + 6 + "px";
    const dx = g.left + g.width / 2 - (a.left + 8 + fw / 2), dy = g.top + g.height / 2 - (a.top + 6 + 16);
    fly.animate([
      { transform: "translate(0, 0) scale(1)", opacity: 1 },
      { transform: `translate(${dx * 0.55}px, ${dy * 0.55 - 18}px) scale(.7) rotate(-6deg)`, opacity: 1, offset: 0.55 },
      { transform: `translate(${dx}px, ${dy}px) scale(.04) rotate(-24deg)`, opacity: 0 },
    ], { duration: 760, delay: 280, easing: "cubic-bezier(.55, 0, .7, .2)", fill: "both" }).finished.then(() => fly.remove(), () => fly.remove());
  }
  gate._t1 = setTimeout(() => gate.classList.add("is-open"), quiet ? 0 : 420);
  gate._t2 = setTimeout(() => gate.classList.remove("is-dialing", "is-open"), quiet ? 900 : 1700);
}
function portalArrive(root) {
  const gate = root.querySelector(".pg");
  if (!gate || gate.classList.contains("is-dialing")) return;
  gate.classList.remove("is-arrive"); void gate.getBoundingClientRect();
  gate.classList.add("is-arrive");
  clearTimeout(gate._t3); gate._t3 = setTimeout(() => gate.classList.remove("is-arrive"), 1400);
}
function mountClip(root, compact, alive) {
  const gen = (root._clipGen = (root._clipGen || 0) + 1);
  root.innerHTML = `<div class="clip${compact ? " clip-compact" : ""}">
    <div class="portal-dial">${portalGate(compact ? 56 : 188)}
    <form class="clip-send">${compact ? "" : `<p class="placard portal-tag">Outgoing · to every device with the portal on</p>`}<textarea class="clip-input" rows="${compact ? 1 : 4}" aria-label="Send to your other devices" placeholder="${compact ? "Paste here to send it to your other devices…" : "Type or paste text, or paste an image, to send it to your other devices"}"></textarea>
      <div class="row-actions"><button type="button" class="btn${compact ? " small" : ""}" data-clip-mine>${ICONS.paste}Send my clipboard</button>${compact ? `<a class="btn small ghost" href="#/portals">Open ${esc(N("clip"))}</a>` : ""}<span class="grow"></span>
      <button class="btn primary${compact ? " small" : ""}">${ICONS.send}Send</button></div></form></div>
    ${compact ? "" : `<p class="placard portal-tag portal-in">Arrivals</p>`}
    <div class="clip-list"><p class="hint">Loading…</p></div>
    ${compact ? "" : `<p class="hint"><b>Every device with the shared clipboard on can read this</b> (choose which under Devices), and computers that sync their clipboard get it too. Kept in the hub's memory only, gone after <span class="clip-hours">24</span> hours or a restart.
      <button type="button" class="linkish" data-clip-clear>Clear all</button></p>`}</div>`;
  const q = (sel) => root.querySelector(sel);
  const input = q(".clip-input");
  let cleared = null, latest = 0, items = [], drawn = null;
  const draw = () => {
    const list = q(".clip-list");
    if (!list) return;
    const shown = items.slice().reverse().slice(0, compact ? 2 : 20);
    const fresh = drawn ? shown.filter((i) => !drawn.has(i.id)) : [];
    drawn = new Set(items.map((i) => i.id));
    list.innerHTML = shown.length ? shown.map((i) => clipItemHtml(i, compact, fresh.includes(i))).join("")
      : compact ? `<p class="hint clip-none">Nothing in the portal yet.</p>` : emptyState(ICONS.paste, "Nothing in the portal yet", "Paste something above and it shows up on your other devices.");
    if (fresh.length) portalArrive(root);
  };
  const send = async (text) => {
    if (!text || !text.trim()) return;
    portalSend(root, input, text.trim().replace(/\s+/g, " ").slice(0, 60));
    try { await postJSON("/api/clip/put", { text }); input.value = ""; input.rows = compact ? 1 : 4; toast("Sent to your devices", 1600); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  };
  const sendImage = async (blob) => {
    portalSend(root, input, "Image");
    try { await api("/api/clip/image", { method: "PUT", headers: { "Content-Type": blob.type }, body: blob }); toast("Image sent to your devices", 1600); }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  };
  q(".clip-send").addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
  input.addEventListener("keydown", (e) => {
    // the bar on the home page sends on Enter (Shift+Enter for a new line); the page on Ctrl+Enter
    if (e.key === "Enter" && ((e.ctrlKey || e.metaKey) || (compact && !e.shiftKey))) { e.preventDefault(); send(input.value); }
  });
  input.addEventListener("input", () => { if (compact) input.rows = Math.min(6, Math.max(1, input.value.split("\n").length)); });
  input.addEventListener("paste", (e) => {
    const f = [...(e.clipboardData && e.clipboardData.files || [])].find((x) => /^image\/(png|jpeg)$/.test(x.type));
    if (f) { e.preventDefault(); sendImage(f); }
  });
  q("[data-clip-mine]").addEventListener("click", async () => {
    try {
      if (navigator.clipboard.read) {
        for (const it of await navigator.clipboard.read()) {
          const t = it.types.find((x) => x === "image/png");
          if (t) return sendImage(await it.getType(t));
        }
      }
      send(await navigator.clipboard.readText());
    } catch { toast("The browser didn't allow reading the clipboard", { type: "info", desc: "Paste into the box instead (Ctrl+V or long-press › Paste)." }); input.focus(); }
  });
  const clr = q("[data-clip-clear]");
  if (clr) clr.addEventListener("click", async () => { await postJSON("/api/clip/clear", {}).catch(() => {}); items = []; draw(); });
  root.addEventListener("click", async (e) => {
    const c = e.target.closest("[data-clip-copy]"), d = e.target.closest("[data-clip-del]");
    if (d) { await postJSON("/api/clip/delete", { id: d.dataset.clipDel }).catch(() => {}); items = items.filter((i) => i.id !== d.dataset.clipDel); return draw(); }
    if (!c) return;
    const it = items.find((i) => i.id === c.dataset.clipCopy);
    if (!it) return;
    try {
      if (it.kind === "text") await navigator.clipboard.writeText(it.text);
      else {
        const blob = await fetch(`/api/clip/img/${it.id}`).then((r) => r.blob());
        await navigator.clipboard.write([new ClipboardItem({ [blob.type]: blob })]);
      }
      toast("Copied", 1200);
    } catch { toast("Couldn't copy here", { type: "error", desc: it.kind === "text" ? "Select the text and copy it." : "Long-press the image to copy or save it." }); }
  });
  (async () => {
    while (gen === root._clipGen && alive()) {
      try {
        const r = await api(`/api/clip?after=${latest}&wait=${latest ? 25 : 0}`);
        if (gen !== root._clipGen) return;
        const hrs = q(".clip-hours"); if (hrs) hrs.textContent = String(Math.round(r.hours));
        if (cleared !== null && r.cleared !== cleared) items = [];  // emptied from another device
        cleared = r.cleared;
        const seen = new Set(items.map((i) => i.id));
        items = items.concat(r.items.filter((i) => !seen.has(i.id))).slice(-20);
        latest = r.latest;
        draw();
      } catch (err) {
        if (err.data && (err.data.clip_off || err.data.role)) {
          const list = q(".clip-list");
          const why = err.data.clip_off ? "This device can't use the shared clipboard until you turn it on for it under Devices (it needs the PIN)." : err.message;
          if (list) list.innerHTML = compact ? `<p class="hint">${ICONS.lock} ${esc(why)}</p>` : emptyState(ICONS.lock, "The shared clipboard is off for this device", esc(why));
          const f = q(".clip-send"); if (f) f.hidden = true;
          return;
        }
        await new Promise((res) => setTimeout(res, 3000));
      }
    }
  })();
}
function renderPortals() {
  $("#main").innerHTML = `<div class="page-head"><div><h1>${TH("clip")}</h1>
    ${lede("Paste here and it shows up on your other devices.")}</div></div>
    <section class="portal-page" id="portalPage"></section>`;
  const root = $("#portalPage");
  mountClip(root, false, () => parseHash().page === "portals" && root.isConnected);
  if (!matchMedia("(hover: none)").matches) root.querySelector(".clip-input").focus();
}
// The home page's bar is one element kept across re-renders (the page redraws
// itself every few seconds), so a half-typed message is never lost.
let homePortal = null;
function mountHomePortal() {
  const slot = $("#portalSlot");
  if (!slot) return;
  const onHome = () => !parseHash().page && !parseHash().share;
  if (!homePortal) { homePortal = document.createElement("section"); homePortal.className = "portal-bar"; homePortal.setAttribute("aria-label", N("clip")); }
  slot.replaceWith(homePortal);
  if (!homePortal._live || homePortal._live.done) {
    const live = { done: false };
    homePortal._live = live;
    mountClip(homePortal, true, () => { const ok = onHome() && homePortal.isConnected; if (!ok) live.done = true; return ok; });
  }
}
$("#logoutBtn").addEventListener("click", async () => { await api("/api/logout", { method: "POST" }).catch(() => {}); showLogin(); });
$("#newFolderBtn").addEventListener("click", () => newFolder());
async function newFolder() {
  $("#menu").hidden = true;
  const name = await promptDialog("New folder", "Untitled folder", "Create", `In ${destLabel(destOf(state.share, state.path))}`);
  if (!name) return;
  try {
    await postJSON("/api/mkdir", { share: state.share, path: state.path, name });
    toast(`Created “${name}”`, { type: "success" });
    render();
  } catch (err) { toast(err.message, { type: "error" }); }
}

// Sharing to other apps sends a cleaned copy by default (switch in the menu).
// Saving to your own device always keeps the original, metadata included.
function cleanOnShare() { return localGet("cleanShare") !== "0"; }
$("#plainNamesToggle").checked = plainNames();
$("#plainNamesToggle").addEventListener("change", (e) => { localSet("plainNames", e.target.checked ? "1" : "0"); paintNames(); render(); });
function paintNames() {
  // The few names written into the page itself.
  document.querySelectorAll("[data-name-key]").forEach((el) => { el.textContent = N(el.dataset.nameKey); });
}
paintNames();
$("#cleanShareToggle").checked = cleanOnShare();
$("#cleanShareToggle").addEventListener("change", (e) => {
  localSet("cleanShare", e.target.checked ? "1" : "0");
  toast(e.target.checked ? "Shared photos will have location and camera details removed." : "Shared photos will keep all their details.");
});

// ---- notifications when work finishes (this browser only, off until turned on)
// Only while this page is in the background, and in fixed words: never a
// file, folder, device or wormhole name, because a notification can show on a
// lock screen and some systems copy them to other devices.
const NOTE_WORDS = {
  transfer: ["Transfer finished", "A transfer on Stargate is done."],
  transfer_failed: ["Transfer needs a look", "A transfer on Stargate finished with problems."],
  uploads: ["Uploads finished", "Everything you sent from this device has arrived."],
  uploads_failed: ["Some uploads didn't finish", "Open Stargate to see which, and try them again."],
  arrival: ["Files arrived", "Another device sent files to Stargate."],
  pipeline: ["Wormhole finished", "A wormhole on Stargate finished its run."],
  pipeline_problem: ["Wormhole needs a look", "Open Stargate's wormholes to see what happened."],
};
function notifyOn() { return localGet("notify") === "1" && "Notification" in window && Notification.permission === "granted"; }
function notifyWork(kind) {
  if (!notifyOn() || !document.hidden || !NOTE_WORDS[kind]) return;
  const [title, body] = NOTE_WORDS[kind], opts = { body, tag: "stargate-" + kind, icon: "/icon.svg" };
  try {
    const n = new Notification(title, opts);
    n.onclick = () => { window.focus(); n.close(); };
  } catch {  // Chrome on Android only shows them through the service worker
    if (navigator.serviceWorker) navigator.serviceWorker.ready.then((r) => r.showNotification(title, opts)).catch(() => {});
  }
}
const notifyBox = $("#notifyToggle");
if (notifyBox) {
  if (!("Notification" in window)) notifyBox.closest("label").hidden = true;
  notifyBox.checked = notifyOn();
  notifyBox.addEventListener("change", async (e) => {
    if (!e.target.checked) { localSet("notify", "0"); return toast("No more notifications from this browser."); }
    const p = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
    if (p !== "granted") {
      e.target.checked = false;
      return toast("The browser didn't allow notifications", { type: "info", desc: "Allow them for this site in the browser's settings, then turn this on again." });
    }
    localSet("notify", "1");
    toast("You'll get a notification when work finishes while Stargate is in the background.", { desc: "They never name a file or folder." });
  });
}

function postJSON(url, body) {
  return api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

/* ------------------------------------------------------------ selection */

$("#selectBtn").addEventListener("click", () => {
  $("#menu").hidden = true;
  state.selecting = true; state.selected.clear();
  $("#main").classList.add("selecting");
  $("#selectBar").hidden = false; $("#uploadFab").hidden = true;
  updateSel();
});
function exitSelect() {
  state.selecting = false; state.selected.clear();
  $("#main").classList.remove("selecting");
  $("#selectBar").hidden = true; $("#uploadFab").hidden = !state.share || !writable(state.share);
  paintPeek();
}
function toggleSel(el, key) {
  if (state.selected.has(key)) state.selected.delete(key); else state.selected.add(key);
  el.classList.toggle("sel", state.selected.has(key));
  updateSel();
  const ent = shown(key);
  if (state.selected.has(key) && ent && ent.kind === "image") prefetch(ent);
}
function selectedEntries() { return [...state.selected].map(shown).filter(Boolean); }
function updateSel() {
  const n = state.selected.size;
  $("#selCount").textContent = String(n);
  const sel = selectedEntries();
  const ro = sel.some((f) => !writable(f.share)) || (!sel.length && !writable(state.share));
  const files = sel.filter((f) => !f.dir).length;
  $("#selRename").hidden = n !== 1 || ro;
  $("#selInfo").hidden = n !== 1 || !files;
  $("#selMove").hidden = ro;
  $("#selDelete").hidden = ro;
  $("#selCopy").hidden = false;
  $("#selShare").hidden = $("#selDownload").hidden = $("#selSend").hidden = n > 0 && !files;
  $("#selFav").hidden = $("#selAlbum").hidden = isView() || (n > 0 && !files);
  if (isView()) $("#selSend").hidden = true;
  paintPeek();  // the panel follows the selection
}
function refreshView() { if (parseHash().page === "search") runSearch(); else render(); }
$("#selDone").addEventListener("click", () => { exitSelect(); refreshView(); });
$("#selDownload").addEventListener("click", () => {
  selectedEntries().forEach((f, i) => setTimeout(() => downloadFile(f), i * 400));
});
$("#selShare").addEventListener("click", () => shareFiles(selectedEntries()));
$("#selSend").addEventListener("click", () => sendToDevice(selectedEntries()));
$("#selInfo").addEventListener("click", () => showInfo(selectedEntries()[0]));
$("#selRename").addEventListener("click", () => renameEntry(selectedEntries()[0]));
$("#selDelete").addEventListener("click", () => deleteEntries(selectedEntries()));
$("#selCopy").addEventListener("click", () => selectedEntries().length ? runAction("copy-to", selectedEntries()) : toast("Select something first"));
$("#selZip").addEventListener("click", () => selectedEntries().length ? saveZip(selectedEntries()) : toast("Select something first"));
$("#selFav").addEventListener("click", () => { const f = selectedEntries().filter((x) => !x.dir); return f.length ? setFav(f, !f.every(isFav)) : toast("Select some files first"); });
$("#selAlbum").addEventListener("click", () => { const f = selectedEntries().filter((x) => !x.dir); return f.length ? addToAlbum(f) : toast("Select some files first"); });
$("#selMove").addEventListener("click", () => selectedEntries().length ? runAction("move-to", selectedEntries()) : toast("Select something first"));

/* ------------------------------------------------------------ share / download */

// Save always gives you the untouched original, hidden details included.
function downloadFile(entry) {
  const a = document.createElement("a");
  a.href = fileUrl(entry) + "?dl=1";
  a.download = entry.name;
  document.body.appendChild(a); a.click(); a.remove();
}

function shareUrl(entry) { return cleanOnShare() ? cleanUrl(entry, false) : fileUrl(entry); }

// Keeps a few photos in memory only (never on disk) so swiping is fast and
// Share works instantly.
function prefetch(entry) {
  const url = shareUrl(entry);
  if (state.blobCache.has(url)) return state.blobCache.get(url).file;
  const file = fetch(url).then((r) => { if (!r.ok) throw new Error(r.statusText); return r.blob(); })
    .then((b) => new File([b], entry.name, { type: b.type || "application/octet-stream" }));
  const rec = { file, objUrl: null };
  file.then((f) => { rec.objUrl = URL.createObjectURL(f); }, () => state.blobCache.delete(url));
  state.blobCache.set(url, rec);
  while (state.blobCache.size > 8) {
    const [k, old] = state.blobCache.entries().next().value;
    if (old.objUrl) URL.revokeObjectURL(old.objUrl);
    state.blobCache.delete(k);
  }
  return file;
}
function forget(entry) {
  for (const [k, rec] of state.blobCache) {
    if (k.startsWith("/f/" + entry.id)) { if (rec.objUrl) URL.revokeObjectURL(rec.objUrl); state.blobCache.delete(k); }
  }
}

async function shareFiles(entries) {
  if (!entries.length) return toast("Select something first");
  if (!navigator.canShare) {
    return toast(window.isSecureContext
      ? "This browser can't share files. Use Save instead."
      : "Sharing to apps needs HTTPS (see the user guide, docs/guide.md). For now: long-press the photo and pick Share, or tap Save.", 6000);
  }
  try {
    const files = await Promise.all(entries.map(prefetch));
    if (!navigator.canShare({ files })) return toast("This browser can't share these files. Use Save instead.");
    await navigator.share({ files });
  } catch (err) {
    if (err.name !== "AbortError") toast("Couldn't share: " + err.message);
  }
}

/* ------------------------------------------------------------ sheet (pop-up panel) */

function openSheet(title, html) {
  $("#sheetTitle").textContent = title;
  // A fresh body each time, so listeners from an earlier sheet don't linger.
  const old = $("#sheetBody"), body = old.cloneNode(false);
  old.replaceWith(body);
  body.innerHTML = html;
  $("#sheet").hidden = false;
  return body;
}
function closeSheet() { $("#sheet").hidden = true; $("#sheetBody").innerHTML = ""; }
$("#sheetClose").addEventListener("click", closeSheet);
$("#sheet").addEventListener("click", (e) => { if (e.target.id === "sheet") closeSheet(); });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!$("#sheet").hidden && $("#dialog").hidden) { e.preventDefault(); closeSheet(); }
  $("#menu").hidden = true; closeCtx();
  document.querySelectorAll(".facet-pop:not(.leaving)").forEach((p) => { armLeave(p); p.hidden = true; });
});
// On a phone, panels are drawers: drag the handle (or the top of the panel) down to close.
function swipeToClose(card, close) {
  let y0 = null, dy = 0;
  card.addEventListener("touchstart", (e) => {
    const body = card.querySelector(".sheet-body");
    if (!matchMedia("(max-width: 860px)").matches || (body && body.contains(e.target) && body.scrollTop > 0) || e.target.closest("input, select, textarea")) return;
    y0 = e.touches[0].clientY; dy = 0; card.style.transition = "none";
  }, { passive: true });
  card.addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    dy = Math.max(0, e.touches[0].clientY - y0);
    card.style.transform = dy ? `translateY(${dy}px)` : "";
  }, { passive: true });
  card.addEventListener("touchend", () => {
    if (y0 === null) return;
    y0 = null; card.style.transition = "transform .2s"; 
    if (dy > 90) { card.style.transform = "translateY(100%)"; setTimeout(() => { card.style.transform = ""; card.style.transition = ""; close(); }, 180); }
    else card.style.transform = "";
  });
}
swipeToClose($("#sheet .sheet-card"), closeSheet);
swipeToClose($("#dialog .dialog-card"), () => dlgResolve && dlgResolve($("#dlgInput").hidden ? false : null));

/* ------------------------------------------------------------ metadata viewer */

async function showInfo(entry) {
  const body = openSheet(entry.name, '<p class="hint">Reading…</p>');
  try {
    renderInfo(entry, await postJSON("/api/meta", { id: entry.id }));
  } catch (err) { body.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}
function renderInfo(entry, meta) {
  let html = "";
  const pc = meta.remote ? shareLabel(entry.share).split(" › ")[0] : "your PC";
  if (meta.remote) html += `<p class="hint">This file is on ${esc(pc)}. These details were read there; the file itself wasn't copied.</p>`;
  if (meta.has_private) html += `<p class="notice">This file carries hidden details${meta.groups.some((g) => g.warn) ? ", <b>including where it was taken</b>" : ""}. They stay on ${esc(pc)} unless you Save or share the original.</p>`;
  else if (meta.has_private === false) html += `<p class="hint">No hidden details found in this file.</p>`;
  for (const g of meta.groups) {
    html += `<h3 class="meta-title${g.warn ? " warn" : ""}">${esc(g.title)}</h3><table class="meta">` +
      g.rows.map(([k, v]) => `<tr><th>${esc(k)}</th><td>${g.pre ? `<pre>${esc(v)}</pre>` : esc(v)}</td></tr>`).join("") + `</table>`;
  }
  if (meta.has_private && meta.purgeable) {
    html += `<p><button class="btn danger" id="purgeBtn">Purge hidden details from this file</button></p>
      <p class="hint">Removes location, camera, dates and app data from the file on your PC. The picture itself isn't touched. This can't be undone.</p>`;
  } else if (meta.has_private && meta.remote) {
    html += `<p class="hint">To purge these details, open Stargate on ${esc(pc)} itself, or Copy to PC first.</p>`;
  } else if (meta.has_private) {
    html += `<p class="hint">Purging works for JPEG and PNG files. Other types can't be cleaned without changing the picture.</p>`;
  }
  const body = $("#sheetBody");
  body.innerHTML = html;
  const btn = body.querySelector("#purgeBtn");
  if (btn) btn.addEventListener("click", async () => {
    if (!await confirmDialog("Purge hidden details?", `This permanently removes location, camera and app details from “${entry.name}” on your PC. The picture itself isn't changed.`, "Purge", true)) return;
    btn.disabled = true;
    try {
      const r = await postJSON("/api/meta/purge", { id: entry.id });
      forget(entry);
      toast(`Purged ${r.removed_bytes.toLocaleString()} bytes of hidden details.`);
      renderInfo(entry, r);
    } catch (err) { toast(err.message); btn.disabled = false; }
  });
}

/* ------------------------------------------------------------ send between devices */

// Files go into the other device's Inbox on the hub. From the PC's folders
// they're copied there directly; from this device they're uploaded.
async function pickDevice(title) {
  const { devices } = await api("/api/devices");
  state.devNames = Object.fromEntries(devices.map((d) => [d.id, d.name]));
  const others = devices.filter((d) => !d.current);
  return new Promise((resolve) => {
    const body = openSheet(title, others.length
      ? `<div class="rows">${others.map((d) => `<button class="row" data-dev="${esc(d.id)}">${ICONS.computer}<span class="nm">${esc(d.name)}<span class="where">last used ${ago(d.last_seen)}</span></span></button>`).join("")}</div>
         <p class="hint">Files land in that device's Inbox on the hub, with all their original details.</p>`
      : `<p class="hint">No other devices are paired yet. Use Menu › Pair another device first.</p>`);
    body.addEventListener("click", (e) => {
      const b = e.target.closest("[data-dev]");
      if (b) { closeSheet(); resolve(b.dataset.dev); }
    });
  });
}
async function sendToDevice(entries) {
  const files = entries.filter((f) => !f.dir);
  if (!files.length) return toast("Select some files first");
  const to = await pickDevice(`Send ${files.length} file${files.length === 1 ? "" : "s"} to…`);
  transfer("copy", files, { to });
}
let sendTarget = null;
$("#sendFromDeviceBtn").addEventListener("click", async () => {
  $("#menu").hidden = true;
  sendTarget = await pickDevice("Send files from this device to…");
  $("#fileInput").click();
});

/* ------------------------------------------------------------ folder picker */

// Pick a destination folder on any device. Read-only folders are shown but
// can't be picked. Optionally choose when the job should run.
function pickFolder(title, onPick, label = "Move here", opts = {}) {
  let cur = null;  // {share, path}
  const body = openSheet(title, "");
  async function draw() {
    let html = "";
    if (!cur) {
      html = devices().filter((d) => d.online && d.shares.length).map((d) => `<div class="pick-dev">${chip(d)}<b>${esc(d.name)}</b></div>
        <div class="rows">${d.shares.map((f) => {
          const w = writable(f.id) || opts.any;
          return `<button class="row${w ? "" : " ro"}" data-share="${esc(f.id)}"${w ? "" : " disabled"}>${ICONS.folder}<span class="nm">${esc(f.name)}</span>${writable(f.id) ? "" : `<span class="meta">${ICONS.lock}Read only</span>`}</button>`;
        }).join("")}</div>`).join("");
    } else {
      const data = await postJSON("/api/list", cur);
      const dirs = data.entries.filter((e) => e.dir).sort((a, b) => NAME_CMP_CASE(a.name, b.name));
      html = `<p class="where-line">${esc(destLabel(cur))}</p>
        <div class="rows"><button class="row" data-up="1">↩ <span class="nm">Up one level</span></button>
        ${dirs.map((d) => `<button class="row" data-dir="${esc(d.name)}">${ICONS.folder}<span class="nm">${esc(d.name)}</span></button>`).join("")}</div>
        ${opts.schedule ? whenPicker() : ""}
        <p class="sheet-actions">${writable(cur.share) ? `<button class="btn ghost" id="pickNew">New folder</button>` : ""}<button class="btn primary" id="pickHere">${esc(label)}</button></p>`;
    }
    body.innerHTML = html;
    const here = body.querySelector("#pickHere");
    if (here) here.addEventListener("click", () => {
      const when = opts.schedule ? readWhen(body) : null;
      if (when === false) return toast("Pick a time in the future.");
      closeSheet(); onPick({ ...cur }, when);
    });
    const nf = body.querySelector("#pickNew");
    if (nf) nf.addEventListener("click", async () => {
      const name = await promptDialog("New folder", "Untitled folder", "Create", `In ${destLabel(cur)}`);
      if (!name) return;
      try { await postJSON("/api/mkdir", { share: cur.share, path: cur.path, name }); cur = { share: cur.share, path: joinPath(cur.path, name) }; draw(); }
      catch (err) { toast(err.message); }
    });
  }
  body.addEventListener("click", (e) => {
    const s = e.target.closest("[data-share]"), d = e.target.closest("[data-dir]"), u = e.target.closest("[data-up]");
    if (s) { if (s.disabled) return; cur = { share: s.dataset.share, path: "" }; }
    else if (d) cur = { share: cur.share, path: joinPath(cur.path, d.dataset.dir) };
    else if (u) cur = cur.path ? { share: cur.share, path: cur.path.split("/").slice(0, -1).join("/") } : null;
    else return;
    draw().catch((err) => toast(err.message));
  });
  draw();
}

/* ------------------------------------------------------------ search */

/* ------------------------------------------------------------ search: shared bits */

// The hub keeps one index of every file on every device (names, folders,
// dates, photo dates and, for the PC, the words inside documents). Searches
// are plain English: "photos from july on laptop", "tax pdf 2025", "over 1 gb".
// What the hub understood comes back as chips you can remove.
function hiName(name, terms) {
  let h = esc(name);
  const ts = (terms || []).filter((t) => t && t.length > 1).map((t) => esc(t).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (ts.length) h = h.replace(new RegExp("(" + ts.join("|") + ")", "gi"), "<mark>$1</mark>");
  return h;
}
function hiSnippet(s) { return esc(s).replace(//g, "<mark>").replace(//g, "</mark>").replace(//g, "…"); }
function searchEntry(e) {
  const x = decorate({ ...e }, e.share, e.parent || "");
  x.skind = e.kind || kindOf(e.name);
  x.kind = e.dir ? "dir" : x.skind === "photo" ? "image" : x.skind === "video" ? "video" : "file";
  return x;
}
function resultIcon(e) {
  if (e.dir) return ICONS.folder;
  if (e.kind === "image" && e.online !== false) return `<img loading="lazy" decoding="async" alt="" src="${thumbUrl(e)}">`;
  return ICONS[KIND_ICON[e.skind] || "file"] || ICONS.file;
}
function whereText(e) { return [e.device, folderName(e.share), ...(e.parent ? e.parent.split("/") : [])].join(" › "); }
async function searchApi(body) { return postJSON("/api/search", body); }
// Opening a result: photos and videos open in the viewer, folders open, other files open in a new tab.
function openResult(e, list) {
  if (e.online === false) return toast(`${e.device} is offline`, { type: "info", desc: "Turn it on (or open the Stargate app on it) to open this file." });
  if (e.dir) return go(e.share, e.rel);
  state.vResults = true;  // opened from search: the viewer offers "Show in folder"
  if (e.kind === "image" || e.kind === "video") {
    state.media = list.filter((x) => (x.kind === "image" || x.kind === "video") && x.online !== false);
    state.shown = new Map(list.map((x) => [x.key, x]));
    return openViewer(Math.max(0, state.media.indexOf(e)));
  }
  openFile(e, list);
}

const SMART = [
  { id: "recent", icon: "clock", title: "Recent", sub: "Changed lately, every device", q: "", sort: "new" },
  { id: "photos", icon: "photo", title: "Photos", sub: "Newest first, by date taken", q: "type:photo", sort: "new" },
  { id: "favs", icon: "star", title: "Favourites", sub: "Starred files, every device", href: "#/favourites" },
  { id: "docs", icon: "doc", title: "Documents", sub: "PDFs, Word, Excel, slides", q: "documents", sort: "new" },
  { id: "big", icon: "big", title: "Large files", sub: "Over 100 MB, biggest first", q: "size:>100mb", sort: "big" },
  { id: "dups", icon: "dup", title: "Duplicates", sub: "Same file in more than one place", view: "dups" },
];

/* ------------------------------------------------------------ command palette */

// ⌘K / Ctrl+K or "/" (shadcn Command, after cmdk): one box to find any file on
// any device, jump to a folder, or run an action. Arrow keys and Enter.
const cmdk = { items: [], sel: 0, seq: 0, timer: null, results: [] };
function openCmdk(q = "") {
  closeCtx(); $("#menu").hidden = true;
  $("#cmdk").hidden = false;
  const inp = $("#cmdkInput");
  inp.value = q;
  cmdkRun();
  setTimeout(() => inp.focus(), 10);
}
function closeCmdk() { $("#cmdk").hidden = true; clearTimeout(cmdk.timer); cmdk.seq++; }
document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-cmdk]");
  if (t) { e.preventDefault(); openCmdk(); }
});
$("#cmdkClose").addEventListener("click", closeCmdk);
$("#cmdk").addEventListener("click", (e) => { if (e.target.id === "cmdk") closeCmdk(); });

function staticCommands() {
  const out = [];
  const w = state.share && writable(state.share) && !parseHash().page;
  for (const v of SMART) out.push({ group: "Smart searches", icon: ICONS[v.icon], title: v.title, sub: v.sub, run: () => v.href ? (location.hash = v.href) : openSearch(v.q, v.view, v.sort) });
  for (const d of devices()) {
    if (!d.online) continue;
    for (const f of d.shares) out.push({ group: "Folders", icon: chip(d), title: f.name, sub: d.name + (writable(f.id) ? "" : " · Read only"), run: () => go(f.id) });
  }
  out.push({ group: "Folders", icon: ICONS.inbox, title: `${N("inbox")} (inbox)`, sub: "Files sent to this device", run: () => go("@inbox") });
  const to = (h) => () => { location.hash = h; };
  const nav = [["Starmap (overview)", ICONS.hub, () => go(null)], ["In transit (transfers)", ICONS.xfer, to("#/transfers")],
    ["Airlock (landing zone, virus check)", ICONS.shield, to("#/landing")], ["Cargo hold (storage): free space, folder sizes, limits", ICONS.storage, to("#/storage")], ["Stars (cloud accounts): Google Drive, Proton Drive sharing", ICONS.cloud, to("#/cloud")], ["Search page with filters", ICONS.search, () => openSearch("")],
    ["Devices, planets and shuttles (linked computers, phones)", ICONS.link, to("#/devices")], ["Pair a shuttle (phone or tablet)", ICONS.phone, to("#/add-device")],
    ["Open as a network drive", ICONS.drive, to("#/drive")],
    ["Wormholes (pipelines): automatic copies and moves", ICONS.flow, to("#/pipelines")], ["Cargo pods (external drives): SSDs, USB sticks, SD cards", ICONS.usb, to("#/drives")],
    ["Flight log (activity log)", ICONS.clock, to("#/activity")],
    ["Diagnostics (health): what needs a look, backups, recovery sheet", ICONS.pulse, to("#/health")],
    ["Favourites", ICONS.star, to("#/favourites")], ["Albums", ICONS.album, to("#/albums")]];
  if (!isView()) nav.push(["Trash: restore deleted files", ICONS.trash, to("#/trash")]);
  if (state.info && state.info.here) nav.push(["This computer: connect, disconnect, folders, settings", ICONS.hub, to("#/computer")]);
  if (state.info && state.info.pc) nav.push(["This PC: every folder on this computer", ICONS.computer, () => go("@pc")]);
  for (const [t, i, r] of nav) out.push({ group: "Go to", icon: i, title: t, run: r });
  if (w) {
    out.push({ group: "Actions", icon: ICONS.upload, title: "Upload files here", sub: destLabel(destOf(state.share, state.path)), run: () => $("#fileInput").click() });
    out.push({ group: "Actions", icon: ICONS.folderPlus, title: "New folder here", run: () => $("#newFolderBtn").click() });
  }
  if (state.share && !parseHash().page) out.push({ group: "Actions", icon: ICONS.checkSq, title: "Select everything here", kbd: MOD + "A", run: () => selectAll() });
  out.push({ group: "Actions", icon: ICONS.send, title: "Send files from this device…", run: () => $("#sendFromDeviceBtn").click() });
  out.push({ group: "Actions", icon: ICONS.sidebar, title: "Fold or unfold the sidebar", kbd: MOD + "B", run: () => setSide(!$("#app").classList.contains("side-collapsed")) });
  for (const [t, v] of [["Light", "light"], ["Dark", "dark"], ["Auto (match the system)", "system"]]) {
    out.push({ group: "Theme", icon: ICONS.sun, title: "Theme: " + t, run: () => { localSet("theme", v); applyTheme(v); } });
  }
  out.push({ group: "Actions", icon: ICONS.command, title: "Keyboard shortcuts", kbd: "?", run: showShortcuts });
  out.push({ group: "Actions", icon: ICONS.logout, title: "Log out", run: () => $("#logoutBtn").click() });
  return out;
}
function cmdMatch(item, q) {
  const hay = (item.title + " " + (item.sub || "") + " " + item.group).toLowerCase();
  return q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w));
}
function cmdkRun() {
  const q = $("#cmdkInput").value.trim();
  const base = staticCommands();
  clearTimeout(cmdk.timer);
  if (!q) {
    cmdk.results = [];
    $("#cmdkChips").innerHTML = "";
    $("#cmdkStatus").textContent = indexStatusText();
    return cmdkPaint(base.filter((i) => i.group !== "Theme"));
  }
  const local = base.filter((i) => cmdMatch(i, q)).slice(0, 12);
  const searching = { group: "Files", icon: ICONS.spin, title: "Searching every device…", run: () => openSearch(q), dim: true };
  cmdkPaint([searching, ...local]);
  const seq = ++cmdk.seq;
  cmdk.timer = setTimeout(async () => {
    let r;
    try { r = await searchApi({ q, limit: 8 }); } catch (err) { r = { results: [], error: err.message }; }
    if (seq !== cmdk.seq) return;
    const list = (r.results || []).map(searchEntry);
    cmdk.results = list;
    $("#cmdkChips").innerHTML = (r.chips || []).map((c) => `<span class="chip">${esc(c.label)}</span>`).join("");
    const files = list.map((e) => ({
      group: "Files", icon: `<span class="ci-icon">${resultIcon(e)}</span>`, title: e.name, terms: r.terms,
      sub: (e.snippet ? null : whereText(e)), snippet: e.snippet, where: whereText(e), off: e.online === false,
      run: () => openResult(e, list),
    }));
    const more = r.total > list.length || list.length
      ? [{ group: "Files", icon: ICONS.search, title: r.total > list.length ? `See all ${r.total.toLocaleString()} results` : "Open on the search page", sub: "With filters for type, device, date and size", run: () => openSearch(q) }]
      : [{ group: "Files", icon: ICONS.search, title: r.error ? "Search didn't work" : "No files match", sub: r.error || "Try fewer words, or open the search page for filters", run: () => openSearch(q), dim: true }];
    $("#cmdkStatus").textContent = r.live ? "Searching live (the index is still being built)" : indexStatusText();
    cmdkPaint([...files, ...more, ...local]);
  }, 140);
}
function cmdkPaint(items) {
  cmdk.items = items; cmdk.sel = items.findIndex((i) => !i.dim); if (cmdk.sel < 0) cmdk.sel = 0;
  const groups = [];
  for (const it of items) { let g = groups.find((x) => x.name === it.group); if (!g) groups.push(g = { name: it.group, items: [] }); g.items.push(it); }
  let n = 0;
  $("#cmdkList").innerHTML = groups.map((g) => `<div class="cmdk-group" role="group" aria-label="${esc(g.name)}"><div class="cmdk-heading">${esc(g.name)}</div>${g.items.map((it) => {
    const i = items.indexOf(it); n++;
    const sub = it.snippet ? `<small class="snip">${hiSnippet(it.snippet)}</small><small>${esc(it.where)}</small>` : it.sub ? `<small>${esc(it.sub)}</small>` : "";
    return `<button class="cmdk-item${it.off ? " off" : ""}" role="option" id="ci${i}" data-ci="${i}" aria-selected="${i === cmdk.sel}">${it.icon}<span class="ci-text"><b>${it.terms ? hiName(it.title, it.terms) : esc(it.title)}</b>${sub}</span>${it.off ? `<span class="badge outline">Offline</span>` : ""}${it.kbd ? `<kbd>${esc(it.kbd)}</kbd>` : ""}</button>`;
  }).join("")}</div>`).join("") || `<div class="cmdk-empty">Nothing matches.</div>`;
  $("#cmdkInput").setAttribute("aria-activedescendant", "ci" + cmdk.sel);
}
function cmdkMove(d) {
  const n = cmdk.items.length;
  if (!n) return;
  cmdk.sel = (cmdk.sel + d + n) % n;
  $("#cmdkList").querySelectorAll("[data-ci]").forEach((b) => b.setAttribute("aria-selected", String(+b.dataset.ci === cmdk.sel)));
  const el = $("#ci" + cmdk.sel);
  if (el) el.scrollIntoView({ block: "nearest" });
  $("#cmdkInput").setAttribute("aria-activedescendant", "ci" + cmdk.sel);
}
function cmdkPick(i) {
  const it = cmdk.items[i];
  if (!it) return;
  closeCmdk();
  it.run();
}
$("#cmdkInput").addEventListener("input", cmdkRun);
$("#cmdkInput").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); cmdkMove(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); cmdkMove(-1); }
  else if (e.key === "Enter") { e.preventDefault(); cmdkPick(cmdk.sel); }
  else if (e.key === "Escape") { e.preventDefault(); closeCmdk(); }
});
$("#cmdkList").addEventListener("click", (e) => { const b = e.target.closest("[data-ci]"); if (b) cmdkPick(+b.dataset.ci); });
$("#cmdkList").addEventListener("pointermove", (e) => {
  const b = e.target.closest("[data-ci]");
  if (b && +b.dataset.ci !== cmdk.sel) { cmdk.sel = +b.dataset.ci; $("#cmdkList").querySelectorAll("[data-ci]").forEach((x) => x.setAttribute("aria-selected", String(x === b))); }
});
function indexStatusText() {
  const idx = state.info && state.info.search;
  if (!idx) return "";
  const n = idx.devices.reduce((a, d) => a + (d.count || 0), 0);
  return `${n.toLocaleString()} files indexed on ${idx.devices.length} device${idx.devices.length === 1 ? "" : "s"}${idx.reading ? ` · reading ${idx.reading.toLocaleString()} more` : ""}`;
}

/* ------------------------------------------------------------ search page */

// The full search: the same box, plus what was understood (removable chips),
// filter buttons with counts (shadcn's faceted filter), smart views, and
// results with the matching words from inside documents.
function openSearch(q = "", view = null, sort = null) {
  history.pushState({ q, view, sort }, "", "#/search");
  render();
}
const S = { seq: 0, timer: null, last: null };
function searchState() { const st = history.state || {}; return { q: st.q || "", view: st.view || null, sort: st.sort || null }; }
function setSearchState(patch, push = false) {
  const st = { ...searchState(), ...patch };
  history[push ? "pushState" : "replaceState"](st, "", "#/search");
  lastNav = location.hash + JSON.stringify(history.state);
}
function renderSearchPage() {
  const { q } = searchState();
  $("#main").innerHTML = `<div class="search-page">
    <div class="page-head"><div><h1>Search</h1>${lede("Every device at once: names, dates and the words inside documents.")}</div></div>
    <form class="search-box" id="sForm" role="search">${ICONS.search}
      <input id="sInput" type="search" value="${esc(q)}" placeholder="Try “photos from july on laptop”, “lease pdf”, “over 1 gb”" autocomplete="off" spellcheck="false" enterkeyhint="search" aria-label="Search every device"></form>
    <div class="chips" id="sChips"></div>
    <div class="filters" id="sFilters"></div>
    <div class="views" id="sViews"></div>
    <div id="sResults"></div>
  </div>`;
  const inp = $("#sInput");
  inp.addEventListener("input", () => { clearTimeout(S.timer); S.timer = setTimeout(() => { setSearchState({ q: inp.value, view: null }); runSearch(); }, 220); });
  $("#sForm").addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(S.timer); setSearchState({ q: inp.value, view: null }); runSearch(); inp.blur(); });
  if (!q && !matchMedia("(max-width: 860px)").matches) setTimeout(() => inp.focus(), 30);
  runSearch();
}
function paintViews() {
  const st = searchState();
  $("#sViews").innerHTML = SMART.map((v) => {
    const on = !v.href && (st.view ? st.view === v.view : !v.view && st.q === v.q && (st.sort || "") === (v.sort || "") && (v.q || v.sort));
    return `<button class="view-card${on ? " on" : ""}" data-smart="${v.id}"><span class="vi">${ICONS[v.icon]}</span><span><b>${esc(v.title)}</b><small>${esc(v.sub)}</small></span></button>`;
  }).join("");
}
async function runSearch() {
  const st = searchState();
  const seq = ++S.seq;
  paintViews();
  const box = $("#sResults");
  if (!box) return;
  if (!st.q.trim() && !st.view && !st.sort) st.sort = "new";
  box.innerHTML = `<div class="rows">${'<div class="row"><span class="skel sk-thumb"></span><span class="skel sk-line"></span><span class="skel sk-meta"></span></div>'.repeat(6)}</div>`;
  let r;
  if (SBAND.q !== st.q) { SBAND.q = st.q; SBAND.all = false; }
  try { r = await searchApi({ q: st.q, view: st.view, sort: st.sort, limit: 200, smart_limit: SBAND.all ? 500 : 50 }); }
  catch (err) { if (seq === S.seq) box.innerHTML = emptyState(ICONS.bad, "Search didn't work", esc(err.message)); return; }
  if (seq !== S.seq || !$("#sResults")) return;
  S.last = r;
  if (st.view === "dups") return paintDups(r);
  paintChips(r, st.q);
  paintFilters(r, st.q);
  const list = r.results.map(searchEntry);
  state.shown = new Map(list.map((e) => [e.key, e]));
  state.media = list.filter((e) => (e.kind === "image" || e.kind === "video") && e.online !== false);
  const band = smartBand(r);
  const label = !st.q.trim() && !st.view ? "Recently changed on every device" : `${r.total.toLocaleString()} result${r.total === 1 ? "" : "s"}${band && SBAND.list.length ? " by name or text" : ""}`;
  const sortSel = `<select id="sSort" aria-label="Sort results">${[["relevance", "Best match"], ["new", "Newest"], ["old", "Oldest"], ["big", "Largest"], ["small", "Smallest"], ["name", "Name"]]
    .map(([v, l]) => `<option value="${v}"${(r.sort || "relevance") === v ? " selected" : ""}>${l}</option>`).join("")}</select>`;
  let html = band + `<div class="res-head"><span><b class="fg">${label}</b>${r.truncated ? ` · showing the first ${list.length}` : ""}${r.live ? " · searching live while the index is built" : ""}</span><span class="grow"></span>
    ${list.length ? `<button class="btn ghost small" id="sSelect">${ICONS.checkSq}Select</button>` : ""}${sortSel}</div>`;
  if (!list.length && band) {
    html += `<p class="muted sband-none">No files match by name or text.</p>`;
  } else if (!list.length) {
    html += emptyState(ICONS.search, "No files match", st.q ? "Try fewer words, or remove a filter above. Text inside documents on linked computers is only searched if that computer allows it." : "Nothing indexed yet.",
      r.chips && r.chips.length ? `<button class="btn" data-clear-search>${ICONS.x}Clear filters</button>` : "");
  } else {
    html += `<div class="rows">${list.map((e) => resultRow(e, r.terms)).join("")}</div>`;
  }
  html += indexNote(r.index);
  $("#sResults").innerHTML = html;
  if (band) tlSoon();  // the band's tiles come through the batched thumbnail loader
  $("#sSort").addEventListener("change", (e) => { setSearchState({ sort: e.target.value === "relevance" ? null : e.target.value }); runSearch(); });
  const sb = $("#sSelect"); if (sb) sb.addEventListener("click", () => $("#selectBtn").click());
  paintPeek();
}
// Smart search's band above the results: photos that look like the
// query's words (the hub's model), with the query's filters and this device's
// folders applied. No strong match, no band.
const SBAND = { q: null, all: false, list: [], ents: [], seen: "" };
function smartBand(r) {
  const sm = r.smart;
  SBAND.list = []; SBAND.ents = [];
  if (!sm) return "";
  const ents = sm.results.map((e) => { const x = searchEntry(e); x.key = "band:" + x.key; x.band = true; return x; });
  SBAND.ents = ents;
  SBAND.list = ents.filter((x) => x.online !== false);
  ents.forEach((x) => state.shown.set(x.key, x));
  const still = sm.progress ? `<p class="sband-note">${ICONS.info}<span>Still looking at photos: <span class="num">${sm.progress.done.toLocaleString()}</span> of <span class="num">${sm.progress.total.toLocaleString()}</span></span></p>` : "";
  if (!sm.results.length) return still;
  // the best 50 as a grid, Show all after them; past 500 it shows the best 500 and says so
  const more = sm.total <= sm.results.length ? "" : !SBAND.all
    ? `<div class="sband-more"><button class="btn small" data-sband-all>Show all <span class="num">${sm.total.toLocaleString()}</span> ›</button></div>`
    : `<p class="sband-more muted">Showing the best <span class="num">${sm.results.length.toLocaleString()}</span></p>`;
  // A new query's photos arrive in a quick stagger; the same band drawn again doesn't replay it
  const seen = sm.query + "|" + location.hash;
  const enter = seen !== SBAND.seen ? " enter" : "";
  SBAND.seen = seen;
  return `<section class="sband${SBAND.all ? " all" : ""}${enter}" aria-label="Photos that look like ${esc(sm.query)}">
    <div class="sband-h"><b class="fg">Photos that look like “${esc(sm.query)}”</b><span class="muted num">${sm.total.toLocaleString()}</span></div>
    <div class="sband-row">${ents.map((x) => tlineTile(x)).join("")}</div>${more}${still}</section>`;
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-sband-all]")) return;
  SBAND.all = true;
  const band = e.target.closest(".sband");
  if (band) sbandGrow(band.offsetHeight);
  if (parseHash().page === "search") runSearch(); else ffSmart(true);
});
// Show all: once the bigger band is drawn, it grows open from where it was;
// the new photos (after the first 50) fade up as it does.
function sbandGrow(from) {
  if (reducedMotion() || !document.body.animate) return;
  const t0 = performance.now();
  (function wait() {
    const s = document.querySelector(".sband.all");
    if (!s) { if (performance.now() - t0 < 6000) requestAnimationFrame(wait); return; }
    const to = s.offsetHeight;
    if (to <= from + 2) return;
    s.classList.add("grow");
    s.style.overflow = "hidden";
    const done = () => { s.style.overflow = ""; s.classList.remove("grow"); };
    s.animate([{ height: from + "px" }, { height: to + "px" }], { duration: Math.min(520, 240 + (to - from) / 6), easing: "cubic-bezier(.2, .8, .2, 1)" }).finished.then(done, done);
  })();
}
function resultRow(e, terms) {
  const dev = devices().find((d) => d.id === e.dev) || { hue: hueFor(e.dev), name: e.device };
  const idx = state.media.indexOf(e);
  const meta = `<span class="res-meta"><span class="badge outline dev-badge hue-${dev.hue}">${esc(e.device)}</span>${e.online === false ? `<span class="badge secondary">Offline</span>` : ""}
    ${e.dir ? "" : `<span class="meta num">${fmtSize(e.size)}${e.mtime || e.taken ? " · " + fmtDate(e.taken || e.mtime) : ""}</span>`}</span>`;
  const inner = `<span class="thumb${e.dir ? " dir" : ""}">${resultIcon(e)}</span><span class="nm"><span class="rn">${hiName(e.name, terms)}</span>
    <span class="where">${esc(whereText(e))}</span>${e.snippet ? `<span class="snippet">${hiSnippet(e.snippet)}</span>` : ""}</span>${meta}`;
  const cls = "row result" + (e.online === false ? " offline" : "") + (state.selected.has(e.key) ? " sel" : "");
  if (e.dir) return navLink(e.share, e.rel, inner, cls).replace("<a ", `<a data-key="${esc(e.key)}" `);
  return `<button class="${cls}" data-key="${esc(e.key)}" data-id="${esc(e.id || "")}"${idx >= 0 ? ` data-idx="${idx}"` : ""} draggable="true">${inner}</button>`;
}
function indexNote(idx) {
  if (!idx) return "";
  const devs = idx.devices.map((d) => `${esc(d.name)} <span class="num">${(d.count || 0).toLocaleString()}</span>`).join(" · ");
  return `<p class="idx-note">${ICONS.info}<span>Index: ${devs}${idx.reading ? ` · reading <span class="num">${idx.reading.toLocaleString()}</span> more files` : ""}. Kept on the hub only${idx.fulltext ? "" : " (names only: this Python has no full-text search)"}.</span></p>`;
}
// What the hub understood, as removable chips. Removing one cuts those words out of the box.
function paintChips(r, q) {
  const chips = (r.chips || []).slice().sort((a, b) => a.start - b.start);
  $("#sChips").innerHTML = chips.length ? `<span class="hint">Understood:</span>` + chips.map((c, i) =>
    `<span class="chip">${esc(c.label)}<button data-unchip="${i}" aria-label="Remove ${esc(c.label)}">${ICONS.x}</button></span>`).join("") +
    `<button class="btn ghost xs" data-clear-search>Clear all</button>` : "";
  $("#sChips").onclick = (e) => {
    const b = e.target.closest("[data-unchip]");
    if (!b) return;
    const c = chips[+b.dataset.unchip];
    setQuery(q.slice(0, c.start) + q.slice(c.end));
  };
}
function setQuery(q) {
  q = q.replace(/\s+/g, " ").trim();
  const inp = $("#sInput"); if (inp) inp.value = q;
  setSearchState({ q, view: null });
  runSearch();
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-clear-search]")) return setQuery("");
  const v = e.target.closest("[data-smart]");
  if (v) {
    const sv = SMART.find((x) => x.id === v.dataset.smart);
    if (sv.href) { location.hash = sv.href; return; }
    const inp = $("#sInput"); if (inp) inp.value = sv.q || "";
    setSearchState({ q: sv.q || "", view: sv.view || null, sort: sv.sort || null });
    runSearch();
  }
});
// Filter buttons (shadcn faceted filter): dashed outline, a popover of
// checkboxes with counts. Each choice is written into the search box as a
// filter word (type:, on:, size:, or a date phrase), so the box always says
// exactly what is being searched.
const DATE_OPTS = [["today", "Today"], ["this week", "This week"], ["this month", "This month"], ["this year", "This year"], ["last year", "Last year"]];
const SIZE_OPTS = [["size:<1mb", "Under 1 MB"], ["size:>10mb", "Over 10 MB"], ["size:>100mb", "Over 100 MB"], ["size:>1gb", "Over 1 GB"]];
function hasTok(q, tok) { return new RegExp(`(^|\\s)${tok.replace(/[.*+?^${}()|[\]\\<>]/g, "\\$&")}(?=\\s|$)`, "i").test(q); }
function paintFilters(r, q) {
  const f = r.facets;
  const chips = r.chips || [];
  const picked = (key) => chips.filter((c) => c.key === key);
  const facet = (id, label, opts, selected, single) => {
    const sel = selected.length ? `<span class="vsep"></span>${selected.length > 2 ? `<span class="badge">${selected.length} selected</span>` : selected.map((s) => `<span class="badge">${esc(s)}</span>`).join("")}` : "";
    return `<div class="facet"><button class="btn" data-facet="${id}" aria-expanded="false">${ICONS.plusCircle}${label}${sel}</button>
      <div class="facet-pop" data-pop="${id}" hidden role="listbox" aria-multiselectable="${!single}">${opts.map((o) =>
        `<button data-tok="${esc(o.tok)}" data-single="${single ? id : ""}" class="${o.on ? "on" : ""}" role="option" aria-selected="${!!o.on}"><span class="cbox">${o.on ? ICONS.check : ""}</span>${o.icon || ""}<span>${esc(o.label)}</span>${o.n != null ? `<span class="n">${o.n.toLocaleString()}</span>` : ""}</button>`).join("")}
        ${selected.length ? `<hr><button data-facet-clear="${id}" class="center">Clear filter</button>` : ""}</div></div>`;
  };
  const kinds = Object.keys(KIND_LABEL).filter((k) => (f && f.kind && f.kind[k]) || hasTok(q, "kind:" + k));
  // An option is ticked if its filter word is in the box, or the hub read the same thing from plain words ("photos", "on laptop").
  const typeWords = picked("type").flatMap((c) => c.label === "Documents" ? ["Documents", "PDFs", "Spreadsheets", "Presentations"] : c.label.split(" or "));
  const devWords = picked("dev").flatMap((c) => c.label.replace(/^On /, "").split(" or "));
  const typeOpts = kinds.map((k) => ({ tok: "kind:" + k, label: KIND_LABEL[k], icon: ICONS[KIND_ICON[k]], n: f && f.kind ? f.kind[k] || 0 : null, on: hasTok(q, "kind:" + k) || typeWords.includes(KIND_LABEL[k]) }));
  const devOpts = (f && f.dev ? f.dev : devices().map((d) => ({ dev: d.id, device: d.name }))).map((d) => ({ tok: "on:" + d.dev, label: d.device + (d.online === false ? " (offline)" : ""), n: d.n, on: hasTok(q, "on:" + d.dev) || devWords.includes(d.device) }));
  const dateOn = picked("date").map((c) => c.label);
  const dateOpts = DATE_OPTS.map(([tok, label]) => ({ tok, label, on: hasTok(q, tok) }));
  const sizeOpts = SIZE_OPTS.map(([tok, label]) => ({ tok, label, on: hasTok(q, tok) }));
  S.facetOn = { type: typeOpts.filter((o) => o.on).map((o) => o.tok), dev: devOpts.filter((o) => o.on).map((o) => o.tok) };
  $("#sFilters").innerHTML = facet("type", "Type", typeOpts, typeOpts.filter((o) => o.on).map((o) => o.label).concat(picked("type").length && !typeOpts.some((o) => o.on) ? picked("type").map((c) => c.label) : []), false)
    + facet("dev", "Device", devOpts, picked("dev").map((c) => c.label.replace(/^On /, "")), false)
    + facet("date", "Date", dateOpts, dateOn, true)
    + facet("size", "Size", sizeOpts, picked("size").map((c) => c.label), true)
    + (chips.length ? `<button class="btn ghost small" data-clear-search>Reset ${ICONS.x}</button>` : "");
}
document.addEventListener("click", (e) => {
  const fb = e.target.closest("[data-facet]");
  const pops = document.querySelectorAll(".facet-pop:not(.leaving)");
  pops.forEach(armLeave);
  if (fb) {
    const pop = fb.parentElement.querySelector(".facet-pop"), open = pop.hidden;
    pops.forEach((p) => { p.hidden = true; p.previousElementSibling.setAttribute("aria-expanded", "false"); });
    pop.hidden = !open; fb.setAttribute("aria-expanded", String(open));
    if (open) { const first = pop.querySelector("button"); if (first) first.focus({ preventScroll: true }); }
    return;
  }
  const opt = e.target.closest(".facet-pop [data-tok]");
  const clr = e.target.closest("[data-facet-clear]");
  if (opt || clr) {
    let q = (searchState().q || "");
    const r = S.last || {};
    const id = opt ? opt.dataset.single : clr.dataset.facetClear;
    const strip = (key) => {
      // remove what the hub read as this kind of filter (natural phrases too)
      const cs = (r.chips || []).filter((c) => c.key === key).sort((a, b) => b.start - a.start);
      for (const c of cs) q = q.slice(0, c.start) + " " + q.slice(c.end);
    };
    if (clr) { strip({ type: "type", dev: "dev", date: "date", size: "size" }[id]); return setQuery(q); }
    const tok = opt.dataset.tok;
    const group = tok.startsWith("kind:") ? "type" : tok.startsWith("on:") ? "dev" : null;
    if (hasTok(q, tok)) q = q.replace(new RegExp(`(^|\\s)${tok.replace(/[.*+?^${}()|[\]\\<>]/g, "\\$&")}(?=\\s|$)`, "i"), " ");
    else if (group && opt.classList.contains("on")) {
      // ticked because of plain words: turn those into filter words, minus this one
      strip(group);
      q = q.trim() + " " + (S.facetOn[group] || []).filter((t) => t !== tok && !hasTok(q, t)).join(" ");
    } else { if (id) strip(id); q = q.trim() + " " + tok; }
    return setQuery(q);
  }
  if (!e.target.closest(".facet-pop")) pops.forEach((p) => { p.hidden = true; });
});
function paintDups(r) {
  $("#sChips").innerHTML = ""; $("#sFilters").innerHTML = "";
  const groups = r.groups || [];
  const wasted = groups.reduce((n, g) => n + g.wasted, 0);
  let html = `<div class="res-head"><span><b class="fg">${groups.length} set${groups.length === 1 ? "" : "s"} of duplicates</b> · ${fmtSize(wasted)} could be freed</span></div>`;
  const all = [];
  if (!groups.length) html += emptyState(ICONS.dup, "No duplicates found", "Files with the same name and size in more than one place show up here (10 KB and up).");
  for (const g of groups) {
    const list = g.files.map(searchEntry); all.push(...list);
    html += `<div class="dup-group"><div class="dup-head">${ICONS.dup}<b>${esc(g.files[0].name)}</b><span>${g.count} copies · ${fmtSize(g.size)} each</span></div>
      <div class="rows">${list.map((e) => resultRow(e, [])).join("")}</div></div>`;
  }
  state.shown = new Map(all.map((e) => [e.key, e]));
  state.media = all.filter((e) => (e.kind === "image" || e.kind === "video") && e.online !== false);
  html += `<p class="idx-note">${ICONS.info}<span>Matched by name and size. Right-click a copy to delete it (it goes to that computer's Recycle Bin), or open both to compare.</span></p>`;
  $("#sResults").innerHTML = html;
  // the media index changed after the rows were built: renumber
  $("#sResults").querySelectorAll("[data-key]").forEach((el) => { const e = shown(el.dataset.key); const i = state.media.indexOf(e); if (i >= 0) el.dataset.idx = i; else delete el.dataset.idx; });
}
// Results on a computer that's switched off can't be opened.
$("#main").addEventListener("click", (e) => {
  const off = e.target.closest(".result.offline");
  if (!off || state.selecting) return;
  e.preventDefault(); e.stopImmediatePropagation();
  const x = shown(off.dataset.key);
  toast(`${x ? x.device : "That computer"} is offline`, { type: "info", desc: "Turn it on (or open the Stargate app on it) to open this file." });
}, true);
/* ------------------------------------------------------------ viewer */

// One viewer for every file. Photos and videos swipe among photos and videos;
// other files step through the other files in the folder. Text, tables,
// documents and ZIP listings are read on the computer that holds the file
// (/v/<id>) and arrive as plain data this page draws itself, so nothing in a
// file ever runs here. PDFs are drawn by pdf.js (vendored, no eval).
const VIEW_EXT = {};
for (const [k, exts] of Object.entries({
  image: "jpg jpeg png gif webp bmp avif heic heif dng cr2 cr3 nef nrw arw srf sr2 raf orf rw2 pef srw 3fr erf kdc",
  video: "mp4 m4v webm mov mkv avi wmv flv mpg mpeg mts m2ts 3gp ts vob",
  audio: "mp3 m4a aac wav flac ogg oga opus weba", pdf: "pdf", table: "csv tsv xlsx xlsm ods", doc: "docx pptx odt odp", zip: "zip",
  text: "txt md markdown log ini cfg conf toml yml yaml json xml html htm css js mjs ts tsx jsx py rb go rs java kt c h cpp hpp cs php sh bash zsh bat cmd ps1 sql svg tex srt vtt env gitignore rtf",
})) exts.split(" ").forEach((x) => { VIEW_EXT[x] = k; });
function viewKind(e) {
  if (e.kind === "image" || e.kind === "video") return e.kind;
  const m = /\.([^.]+)$/.exec(e.name);
  return (m && VIEW_EXT[m[1].toLowerCase()]) || "file";
}
// Every file the viewer opened (and the neighbours it warmed),
// so closing it tells the computer holding each one to remove what it made
// for viewing: previews, playable videos, Drive copies. Nothing is kept on
// this device either: those responses are sent "no-store".
const VIEWED = new Set();
function vSeen(m) { if (m && m.id) VIEWED.add(m.id); }
function viewDone() {
  if (!VIEWED.size) return;
  const ids = [...VIEWED].slice(0, 500); VIEWED.clear();
  try {
    fetch("/api/view/done", { method: "POST", keepalive: true, credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Stargate": "1" }, body: JSON.stringify({ ids }) }).catch(() => {});
  } catch { /* the page is going away */ }
}
window.addEventListener("pagehide", viewDone);
// Still open: a viewer left open longer than 15 minutes keeps what it needs.
setInterval(() => { if (!$("#viewer").hidden && VIEWED.size) postJSON("/api/view/alive", { ids: [...VIEWED].slice(0, 500) }).catch(() => {}); }, 4 * 60 * 1000);
// A photo grows out of its tile into the viewer and shrinks back into
// it on close. A copy of the tile's (sharp, already loaded) thumbnail does the
// flying; it stays over the stage until the big preview is in, so the small
// blurred step never shows as a jump. Reduced motion: no flight.
const FLY_MS = 260, FLY_EASE = "cubic-bezier(.2, .8, .2, 1)";
function fitRect(box, w, h) {
  const k = Math.min(box.width / w, box.height / h), fw = w * k, fh = h * k;
  return { left: box.left + (box.width - fw) / 2, top: box.top + (box.height - fh) / 2, width: fw, height: fh };
}
function tileImgFor(e) {
  if (!e || !e.key) return null;
  const k = CSS.escape(e.key);
  const img = $("#main").querySelector(`.tile[data-key="${k}"] img, .row[data-key="${k}"] .thumb img`)
    || document.querySelector(`.peek .tile[data-key="${k}"] img`);
  if (!img || !img.complete || !img.naturalWidth) return null;
  const r = img.getBoundingClientRect();
  return r.width > 4 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth ? img : null;
}
// The flying photo is laid out once, at the full photo's place (`box`),
// and only its transform and clip move: the graphics card draws the flight and
// the page is never laid out again on the way. At `tile` it is scaled down to
// cover the tile and clipped to it (with the tile's rounded corners), as the
// tile shows it. Returns the keyframe at the tile and the one at the box.
function flyFrames(box, tile, radius) {
  const s = Math.max(tile.width / box.width, tile.height / box.height) || 1;
  const ix = Math.max(0, (box.width - tile.width / s) / 2), iy = Math.max(0, (box.height - tile.height / s) / 2);
  const tx = tile.left - box.left - ix * s, ty = tile.top - box.top - iy * s;
  return [
    { transform: `translate(${tx}px, ${ty}px) scale(${s})`, clipPath: `inset(${iy}px ${ix}px round ${radius / s}px)` },
    { transform: "translate(0px, 0px) scale(1)", clipPath: "inset(0px 0px round 0px)" },
  ];
}
function vFlyDrop(now) {
  const f = state.vFly;
  state.vFly = null;
  clearTimeout(state.vFlyT);
  $("#viewer").classList.remove("v-landing");
  if (now) document.querySelectorAll(".v-fly.opening").forEach((x) => x.remove());  // one still fading too
  if (!f) return;
  if (now || !f.animate) { f.remove(); return; }
  f.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 140, easing: "ease-out", fill: "forwards" }).finished.then(() => f.remove(), () => f.remove());
}
function vFlyOpen(e) {
  vFlyDrop(true);
  if (reducedMotion() || !e || e.kind !== "image") return;
  const src = tileImgFor(e), stage = $("#vStage");
  if (!src || !stage || !document.body.animate) return;
  const a = src.getBoundingClientRect(), to = fitRect(stage.getBoundingClientRect(), src.naturalWidth, src.naturalHeight);
  const f = document.createElement("div");
  f.className = "v-fly opening";
  const im = document.createElement("img");
  im.src = src.currentSrc || src.src; im.alt = "";
  f.appendChild(im);
  Object.assign(f.style, { left: to.left + "px", top: to.top + "px", width: to.width + "px", height: to.height + "px" });
  document.body.appendChild(f);
  state.vFly = f;
  $("#viewer").classList.add("v-landing");
  f.style.transformOrigin = "0 0";
  const go = f.animate(flyFrames(to, a, 8), { duration: FLY_MS, easing: FLY_EASE });
  f._flown = go.finished.catch(() => {});  // the preview takes over only once it has landed
  // A slow preview doesn't keep the photo hidden behind the flown copy
  // (it was 1.6 s, and zooming in the meantime zoomed the hidden photo): soon
  // after landing the stage shows itself, sharpening when the preview arrives.
  // Any zoom or drag before then hands over at once (see imageZoom).
  state.vFlyT = setTimeout(() => { if (state.vFly === f) vFlyDrop(); }, FLY_MS + 250);
}
function vFlyClose(last) {
  if (reducedMotion() || !document.body.animate) return;
  const v = $("#viewer"), stage = $("#vStage");
  const img = stage.querySelector(".v-zoom-box img");
  const ghost = document.createElement("div");
  ghost.className = "v-ghost";
  ghost.style.background = getComputedStyle(v).backgroundColor;
  document.body.appendChild(ghost);
  ghost.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 220, easing: "ease-out", fill: "forwards" }).finished.then(() => ghost.remove(), () => ghost.remove());
  // a zoomed, still-blurred or non-photo stage just fades with the backdrop
  if (!last || last.kind !== "image" || !img || !img.naturalWidth || img.classList.contains("blur") || stage.classList.contains("zoomed")) return;
  const from = img.getBoundingClientRect();
  if (from.width < 4) return;
  const f = document.createElement("div");
  f.className = "v-fly";
  const im = document.createElement("img");
  im.src = img.currentSrc || img.src; im.alt = "";
  f.appendChild(im);
  Object.assign(f.style, { left: from.left + "px", top: from.top + "px", width: from.width + "px", height: from.height + "px", transformOrigin: "0 0" });
  document.body.appendChild(f);
  // after scrollToEntry (queued just before) has brought the tile into view
  setTimeout(() => {
    const t = tileImgFor(last), tile = t && t.closest(".tile, .row");
    const go = t
      ? f.animate(flyFrames(from, t.getBoundingClientRect(), 8).reverse(), { duration: FLY_MS - 20, easing: FLY_EASE, fill: "forwards" })
      : f.animate([{ opacity: 1, transform: "scale(1)" }, { opacity: 0, transform: "scale(.92)" }], { duration: 200, easing: "ease-in", fill: "forwards" });
    if (tile) tile.classList.add("fly-hole");
    const done = () => { f.remove(); if (tile) tile.classList.remove("fly-hole"); };
    go.finished.then(done, done);
  }, 0);
}
// `source` (the Timeline) is a list that grows: { total, offset, more(dir), loadMore(dir) -> Promise }.
function openViewer(idx, list, source) {
  if (!localGet("viewNotice")) { localSet("viewNotice", "1"); toast("Viewing doesn't save files to this device.", 6000); }
  state.vList = list || state.media;
  state.vSource = source || null;
  state.vIndex = -1;  // just opened: no slide
  $("#viewer").hidden = false;
  document.body.style.overflow = "hidden";
  // Coming back, the browser would put back the scroll position from
  // now; the folder may have moved since (the panel, a resize), and the page
  // keeps its place itself. (Set on the folder's own history step.)
  history.scrollRestoration = "manual";
  history.pushState({ ...(history.state || {}), viewer: true }, "", "#/browse");
  showMedia(idx);
  vFlyOpen(vCurrent());
}
// Open a file that isn't a photo or video, stepping through its neighbours.
function openFile(e, list) {
  list = (list || [e]).filter((x) => !x.dir && x.kind !== "image" && x.kind !== "video" && x.online !== false);
  if (!list.includes(e)) list = [e];
  openViewer(list.indexOf(e), list);
}
function vCleanup() {
  if (state.vClean) { try { state.vClean(); } catch { /* already gone */ } }
  state.vClean = null;
}
function closeViewer(fromPop) {
  if (state.vEditor && state.vEditor.dirty()) {
    if (fromPop) history.pushState({ ...(history.state || {}), viewer: true }, "", "#/browse");
    return state.vEditor.close();
  }
  state.vResults = false;
  const last = vCurrent();
  vCleanup();
  // Focus goes back to this item, even if the folder is drawn again first.
  state.focusKey = last && last.key;
  clearTimeout(state.focusKeyT);
  state.focusKeyT = setTimeout(() => { state.focusKey = null; }, 1500);
  setTimeout(() => scrollToEntry(last, true, true), 0);
  vFlyDrop(true);
  vFlyClose(last);
  $("#viewer").hidden = true;
  $("#vStage").innerHTML = "";
  viewDone();
  $("#vStage").className = "v-stage";
  document.body.style.overflow = "";
  if (!fromPop && history.state && history.state.viewer) {
    state.expectPop = Date.now(); history.back();
  } else if (fromPop) setTimeout(() => { history.scrollRestoration = "auto"; }, 300);
  lastNav = location.hash + JSON.stringify(history.state);
}
// Photos open in three steps so they feel instant: the small thumbnail
// (already loaded in the grid) blurred, then a 2048 px preview (a few hundred
// KB instead of a multi-MB original), then the original only if you ask.
function alsoText(m) {
  const w = state.presence && m.id && state.presence[m.id];
  return w ? "✓ also on " + [...new Set(w.map((x) => x.device))].join(", ") : "";
}
function previewUrl(entry) { return "/p/" + entry.id + (state.rot.has(entry.id) ? "?r=" + state.rot.get(entry.id) : ""); }
function vMetaBase(m) {
  return [fmtSize(m.size), m.mtime && fmtDate(m.mtime), isRemote(m.share) && "on " + shareLabel(m.share).split(" › ")[0], alsoText(m)].filter(Boolean);
}
function showMedia(idx) {
  const list = state.vList || state.media;
  const n = list.length;
  if (!n) return closeViewer();
  // Which way we're going, for the slide: only when moving
  // between items of an open viewer, never when it first opens.
  const dir = $("#viewer").hidden || !(state.vIndex >= 0) || n < 2 || idx === state.vIndex ? 0 : idx > state.vIndex ? 1 : -1;
  // A list that grows (the Timeline) doesn't wrap round: past either end it loads more
  const src = state.vSource;
  if (src && (idx >= n || idx < 0)) {
    const dir = idx < 0 ? -1 : 1;
    if (src.more(dir)) {
      // from the file on screen, wherever it is in the list once more has arrived (at either end)
      const from = list[state.vIndex];
      src.loadMore(dir).then((k) => { if (!$("#viewer").hidden && state.vSource === src && k) showMedia(list.indexOf(from) + dir); }, () => {});
      return;
    }
    idx = Math.max(0, Math.min(n - 1, idx));
    if (idx === state.vIndex) return;
  }
  vCleanup();
  idx = (idx + n) % n;
  state.vIndex = idx;
  if (src && idx >= n - 5 && src.more(1)) src.loadMore(1).then(() => { if (state.vSource === src && !$("#viewer").hidden) paintStrip(list, state.vIndex); }, () => {});
  if (src && idx < 5 && src.more(-1)) src.loadMore(-1).then(() => { if (state.vSource === src && !$("#viewer").hidden) paintStrip(list, state.vIndex); }, () => {});
  const m = list[idx];
  vSeen(m);
  const url = fileUrl(m);
  const vk = viewKind(m);
  $("#vName").textContent = m.name;
  $("#vCount").textContent = src ? `${src.pos(m)} / ${src.total}` : n > 1 ? `${idx + 1} / ${n}` : "";
  $("#vPrev").hidden = $("#vNext").hidden = n < 2;
  $("#vDownload").href = url + "?dl=1";
  $("#vDownload").download = m.name;
  const big = vk === "image" && m.size > 1200000 && /\.(jpe?g|png|webp|bmp)$/i.test(m.name);
  $("#vMeta").textContent = vMetaBase(m).join(" · ");
  $("#vFull").hidden = !big;
  viewerExtras(m, vk);
  paintStrip(list, idx);
  const stage = $("#vStage");
  stage.className = "v-stage" + (["image", "video"].includes(vk) ? "" : " is-doc");
  if (dir) { vFlyDrop(true); stage.classList.remove("v-from-l", "v-from-r"); void stage.offsetWidth; stage.classList.add(dir > 0 ? "v-from-r" : "v-from-l"); }
  if (vk === "video") return showVideo(m, stage);
  if (vk === "audio") return showAudio(m, stage);
  if (vk === "pdf") return showPdf(m, stage);
  if (["text", "table", "doc", "zip"].includes(vk)) return showData(m, stage);
  if (vk !== "image") return showNoPreview(m, stage);
  stage.innerHTML = `<div class="v-zoom-box"><img alt="${esc(m.name)}" class="blur" draggable="false"></div>
    <div class="v-zoom-ctl" role="group" aria-label="Zoom"><button type="button" class="icon-btn" data-vz="-1" aria-label="Zoom out (−)">−</button><button type="button" class="v-zoom-pct num" data-vz="0" aria-label="Fit to screen (0)">Fit</button><button type="button" class="icon-btn" data-vz="1" aria-label="Zoom in (+)">+</button></div>`;
  const img = stage.querySelector("img");
  state.vClean = imageZoom(stage, img);
  if (state.info.thumbs) { const tl = tlFor(m); img.src = tl && tl.url ? tl.url : thumbUrl(m); }
  const t0 = performance.now();
  const full = new Image();
  const prog = vProgress(m, stage);  // a photo on the VM or in Drive: how far along
  full.onload = () => {
    prog.stop();
    if (state.vIndex !== idx || !img.isConnected) return;
    img.src = full.src; img.classList.remove("blur");
    // the flown-in copy gives way once the preview is drawn
    const fly = state.vFly;
    if (fly) Promise.all([(img.decode ? img.decode() : Promise.resolve()).catch(() => {}), fly._flown]).then(() => { if (state.vFly === fly && state.vIndex === idx) vFlyDrop(); });
    const ms = Math.round(performance.now() - t0);
    $("#vMeta").textContent = [big ? "Preview" : fmtSize(m.size), big && "original " + fmtSize(m.size), m.mtime && fmtDate(m.mtime), `loaded in ${ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(1) + " s"}`, alsoText(m)].filter(Boolean).join(" · ");
    // Ready the original for Share only after the photo is on screen.
    if (navigator.canShare) prefetch(m).catch(() => {});
  };
  full.onerror = () => { prog.stop(); if (state.vIndex === idx) vFlyDrop(true); if (state.vIndex === idx && img.isConnected) showNoPreview(m, stage, "This browser can't show this photo, and the computer holding it couldn't make a copy that it can."); };
  full.src = previewUrl(m);
  // Warm the neighbours' previews so swiping feels instant.
  [idx + 1, idx - 1].forEach((j) => {
    const nb = list[(j + n) % n];
    if (nb && nb.kind === "image" && nb !== m) { vSeen(nb); if (state.info.thumbs) { const th = new Image(); th.src = thumbUrl(nb); } const im = new Image(); im.src = previewUrl(nb); }
  });
}
// Photos open fitted to the screen. The mouse wheel zooms in and out
// around the pointer, dragging moves a zoomed photo, double-click switches
// between fitted and actual size, and + / − / 0 do the same from the keyboard.
// On a touch screen the photo zooms itself (the page never does):
// two fingers pinch around the point between them, one finger moves a
// zoomed photo, and a double-tap zooms in where you tap (again: back to fit).
// At fit size a swipe or a tap on the sides still changes photo.
const ZOOM_MAX = 8, TAP_ZOOM = 2.5, DOUBLE_TAP_MS = 300;
function imageZoom(stage, img) {
  const box = stage.querySelector(".v-zoom-box"), pct = stage.querySelector(".v-zoom-pct");
  let z = 1, tx = 0, ty = 0, drag = null;
  const quick = matchMedia("(prefers-reduced-motion: reduce)");
  const natural = () => (img.naturalWidth && img.clientWidth ? img.naturalWidth / img.clientWidth : 1);
  const clamp = () => {
    // keep some of the photo on screen: never pan it further than its own edge
    const w = img.clientWidth * z, h = img.clientHeight * z, bw = box.clientWidth, bh = box.clientHeight;
    const L = img.offsetLeft, T = img.offsetTop;
    const minX = Math.min(0, bw - w) - L, maxX = Math.max(0, bw - w) - L;
    const minY = Math.min(0, bh - h) - T, maxY = Math.max(0, bh - h) - T;
    if (w <= bw) tx = (bw - w) / 2 - L; else tx = Math.max(minX, Math.min(maxX, tx));
    if (h <= bh) ty = (bh - h) / 2 - T; else ty = Math.max(minY, Math.min(maxY, ty));
  };
  const paint = (animate) => {
    if (z <= 1.0001) { z = 1; tx = 0; ty = 0; } else clamp();
    img.classList.toggle("v-z-anim", !!animate && !quick.matches);
    img.style.transform = z === 1 ? "" : `translate(${tx}px, ${ty}px) scale(${z})`;
    stage.classList.toggle("zoomed", z > 1);
    pct.textContent = z === 1 ? "Fit" : Math.round(z / natural() * 100) + "%";
  };
  // zoom to `nz` keeping the point (px, py) of the box where it is
  const zoomAt = (nz, px, py, animate) => {
    nz = Math.max(1, Math.min(ZOOM_MAX * Math.max(1, natural()), nz));
    const L = img.offsetLeft, T = img.offsetTop;
    const u = (px - L - tx) / z, v = (py - T - ty) / z;
    tx = px - L - u * nz; ty = py - T - v * nz; z = nz;
    paint(animate);
  };
  const centre = () => [box.clientWidth / 2, box.clientHeight / 2];
  const step = (d) => { if (state.vFly) vFlyDrop(true); const [x, y] = centre(); if (d === 0) { z = 1; paint(true); } else zoomAt(z * (d > 0 ? 1.4 : 1 / 1.4), x, y, true); };
  const rect = () => box.getBoundingClientRect();
  const onWheel = (e) => {
    if (!img.complete || !img.naturalWidth) return;
    e.preventDefault();
    const r = rect(), k = Math.exp(-Math.max(-60, Math.min(60, e.deltaMode ? e.deltaY * 16 : e.deltaY)) / 300);
    zoomAt(z * k, e.clientX - r.left, e.clientY - r.top, false);
  };
  // The mouse always drags the photo, never the browser's own
  // "drag this image somewhere". Zoomed in, it pans. At fit size the
  // photo follows the pointer sideways: let go far enough left or right for
  // the next or previous file, otherwise it springs back.
  // A drag can start anywhere around the photo too, not only on it
  // (a still click there still closes the viewer: see vBackdrop)
  const onDown = (e) => {
    if (e.button !== 0 || e.pointerType === "touch" || (e.target !== img && e.target !== box)) return;
    e.preventDefault();
    drag = { x: e.clientX, y: e.clientY, tx, ty, id: e.pointerId, moved: false };
    box.classList.add("dragging");
  };
  const onMove = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    // capture only once it's really a drag, so a plain click still lands on the photo
    if (!drag.moved && Math.abs(dx) + Math.abs(dy) > 4) { drag.moved = true; try { box.setPointerCapture(e.pointerId); } catch {} }
    if (!drag.moved) return;
    if (z > 1) { tx = drag.tx + dx; ty = drag.ty + dy; paint(false); }
    else { img.classList.remove("v-z-anim"); img.style.transform = `translate(${dx}px, 0)`; }
  };
  const onUp = (e) => {
    if (!drag) return;
    const d = drag, dx = e && e.clientX != null ? e.clientX - d.x : 0;
    drag = null; box.classList.remove("dragging");
    if (d.moved) state.vDragged = Date.now();
    if (z === 1 && d.moved) {
      if (Math.abs(dx) > Math.min(160, box.clientWidth / 6) && state.vList && state.vList.length > 1) { showMedia(state.vIndex + (dx < 0 ? 1 : -1)); return; }
      paint(true);
    }
  };
  img.addEventListener("dragstart", (e) => e.preventDefault());
  const onDbl = (e) => {
    if (e.pointerType === "touch" || lastPointer === "touch") return;  // a finger's double-tap is handled in onTUp
    const r = rect();
    if (z > 1) { z = 1; paint(true); } else zoomAt(Math.max(2, natural()), e.clientX - r.left, e.clientY - r.top, true);
  };
  const fingers = new Map();  // pointerId -> {x, y, x0, y0, t0}
  let pinch = null, tpan = null, gesture = false, lastTap = null;
  const startPinch = () => {
    const [a, b] = [...fingers.values()], r = rect();
    pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, z, tx, ty, mx: (a.x + b.x) / 2 - r.left, my: (a.y + b.y) / 2 - r.top };
    tpan = null;
  };
  const startPan = () => {
    const [f] = [...fingers.values()];
    tpan = z > 1 && f ? { x: f.x, y: f.y, tx, ty } : null;
  };
  const onTDown = (e) => {
    if (e.pointerType !== "touch" || !img.naturalWidth) return;
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t0: Date.now() });
    try { box.setPointerCapture(e.pointerId); } catch {}
    if (fingers.size === 1) gesture = false;
    if (fingers.size === 2) { gesture = true; startPinch(); } else if (fingers.size === 1) startPan();
  };
  const onTMove = (e) => {
    const f = fingers.get(e.pointerId);
    if (!f) return;
    f.x = e.clientX; f.y = e.clientY;
    if (Math.hypot(f.x - f.x0, f.y - f.y0) > 10) gesture = true;
    if (pinch && fingers.size >= 2) {
      const [a, b] = [...fingers.values()], r = rect(), L = img.offsetLeft, T = img.offsetTop;
      const nz = Math.max(1, Math.min(ZOOM_MAX * Math.max(1, natural()), pinch.z * Math.hypot(a.x - b.x, a.y - b.y) / pinch.d));
      const u = (pinch.mx - L - pinch.tx) / pinch.z, v = (pinch.my - T - pinch.ty) / pinch.z;  // the photo's point that was between the fingers
      tx = (a.x + b.x) / 2 - r.left - L - u * nz; ty = (a.y + b.y) / 2 - r.top - T - v * nz; z = nz;
      paint(false);
    } else if (tpan && fingers.size === 1) {
      tx = tpan.tx + f.x - tpan.x; ty = tpan.ty + f.y - tpan.y;
      paint(false);
    }
  };
  const onTUp = (e) => {
    const f = fingers.get(e.pointerId);
    if (!f) return;
    fingers.delete(e.pointerId);
    if (fingers.size === 1) { pinch = null; startPan(); return; }  // one finger left: it moves the photo on
    if (fingers.size) return;
    pinch = null; tpan = null;
    if (e.type !== "pointerup" || gesture || Date.now() - f.t0 > 350) { lastTap = null; return; }
    const now = Date.now();
    if (lastTap && now - lastTap.t < DOUBLE_TAP_MS && Math.hypot(f.x - lastTap.x, f.y - lastTap.y) < 40) {
      lastTap = null;
      clearTimeout(state.vTapTimer);   // the first tap's side-tap (next / previous) is cancelled
      state.vTapEaten = now;           // and this second tap does nothing else
      const r = rect();
      if (z > 1) { z = 1; paint(true); } else zoomAt(TAP_ZOOM, f.x - r.left, f.y - r.top, true);
    } else lastTap = { t: now, x: f.x, y: f.y };
  };
  const onKey = (e) => {
    if ($("#viewer").hidden || !$("#sheet").hidden || !$("#dialog").hidden || (e.target.closest && e.target.closest("input, textarea, select"))) return;
    if (e.key === "+" || e.key === "=") { e.preventDefault(); step(1); }
    else if (e.key === "-" || e.key === "_") { e.preventDefault(); step(-1); }
    else if (e.key === "0") { e.preventDefault(); step(0); }
  };
  const onCtl = (e) => { const b = e.target.closest("[data-vz]"); if (b) step(Number(b.dataset.vz)); };
  const onResize = () => paint(false);
  // The photo you act on is the one on screen: a flown-in copy still
  // covering it gives way the moment you zoom, drag or tap
  const land = () => { if (state.vFly) vFlyDrop(true); };
  ["wheel", "pointerdown", "dblclick"].forEach((t) => box.addEventListener(t, land, { capture: true, passive: true }));
  box.addEventListener("wheel", onWheel, { passive: false });
  box.addEventListener("pointerdown", onDown);
  box.addEventListener("pointermove", onMove);
  box.addEventListener("pointerup", onUp);
  box.addEventListener("pointercancel", onUp);
  box.addEventListener("dblclick", onDbl);
  box.addEventListener("pointerdown", onTDown);
  box.addEventListener("pointermove", onTMove);
  box.addEventListener("pointerup", onTUp);
  box.addEventListener("pointercancel", onTUp);
  stage.addEventListener("click", onCtl);
  document.addEventListener("keydown", onKey);
  window.addEventListener("resize", onResize);
  img.addEventListener("load", () => paint(false));
  state.vZoomed = () => z > 1;
  return () => {
    document.removeEventListener("keydown", onKey);
    window.removeEventListener("resize", onResize);
    stage.removeEventListener("click", onCtl);  // the stage stays; one listener per photo piled up
    state.vZoomed = null;
  };
}
// A thin film strip of the neighbours along the bottom edge
function paintStrip(list, idx) {
  const el = $("#vStrip"), n = list.length;
  if (n < 2) { el.hidden = true; el.innerHTML = ""; return; }
  const from = Math.max(0, Math.min(idx - 7, n - 15)), to = Math.min(n, from + 15);
  const key = `${list.length}:${from}:${to}:${list[from] && list[from].key}`;
  if (el._key !== key) {
    el._key = key;
    let h = "";
    for (let i = from; i < to; i++) {
      const f = list[i];
      const pic = state.info && state.info.thumbs && f.kind === "image" && f.id;
      h += `<button type="button" data-strip="${i}" aria-label="${esc(f.name)}">${pic ? `<img alt="" loading="lazy" src="${thumbUrl(f)}">`
        : f.kind === "video" ? posterHtml(f, "v-strip") : `<span class="v-strip-kind">${ICONS[KIND_ICON[kindOf(f.name)]] || ICONS.file}</span>`}</button>`;
    }
    el.innerHTML = h;
  }
  el.hidden = false;
  el.querySelectorAll("[data-strip]").forEach((b) => { const on = Number(b.dataset.strip) === idx; b.classList.toggle("on", on); if (on) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current"); });
  const cur = el.querySelector(".on");
  // The strip's own scroll only (scrolling it into view also moved the folder behind the viewer)
  if (cur) el.scrollLeft = cur.offsetLeft - (el.clientWidth - cur.offsetWidth) / 2;
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-peek-open]")) return;
  const f = state.cur && shown(state.cur);
  if (f) openEntry(f);
});
$("#vStrip").addEventListener("click", (e) => { const b = e.target.closest("[data-strip]"); if (b) showMedia(Number(b.dataset.strip)); });
function vCurrent() { return (state.vList || state.media)[state.vIndex]; }
function vStill(m) { return !$("#viewer").hidden && vCurrent() === m; }

function showNoPreview(m, stage, why) {
  stage.className = "v-stage is-doc";
  const k = kindOf(m.name);
  stage.innerHTML = `<div class="v-card">${ICONS[KIND_ICON[k]] || ICONS.file}<b>${esc(m.name)}</b><span>${esc(KIND_LABEL[k] ? KIND_LABEL[k].replace(/s$/, "") : "File")} · ${fmtSize(m.size)}</span>
    <p>${esc(why || "There's no preview for this kind of file. Save it to open it in an app on this device.")}</p>
    <div class="v-card-acts"><a class="btn primary" href="${fileUrl(m)}?dl=1" download="${esc(m.name)}">${ICONS.save}Save</a><button class="btn" data-v-info>${ICONS.info}Info</button></div></div>`;
  stage.querySelector("[data-v-info]").addEventListener("click", () => showInfo(m));
}
function vLoading(stage, text, m) {
  stage.innerHTML = `<div class="v-loading">${ICONS.spin}<span>${esc(text || "Opening…")}</span></div>`;
  return m ? vProgress(m, stage.querySelector(".v-loading")) : null;
}
// Opening a file that lives on another computer (the VM) or in a
// Drive account: who it's waiting on, how much has come, how fast, and
// about how long is left (the hub says, /api/opening). Nothing extra shows
// for a file that opens quickly, or for one on this hub.
function vProgress(m, host) {
  const none = { stop() {}, local() {} };
  if (!m || !isRemote(m.share) || !m.id || !host) return none;
  const dev = deviceOf(m.share);
  const who = dev ? dev.name : "the other computer";
  const el = document.createElement("div");
  el.className = "v-prog indet"; el.hidden = true;
  el.setAttribute("role", "status");
  el.innerHTML = `<div class="v-prog-txt num"></div><div class="v-prog-bar"><i></i></div>`;
  host.appendChild(el);
  const t0 = performance.now();
  let stopped = false, timer = 0, mine = null;  // mine: progress the page measures itself (PDF.js)
  const paint = (s) => {
    const secs = (performance.now() - t0) / 1000;
    const txt = el.firstElementChild, bar = el.querySelector("i");
    let line;
    if ((s.stage === "fetching" || s.stage === "receiving") && (s.done || s.total)) {
      const ready = s.total && s.done >= s.total;
      line = ready ? (s.stage === "fetching" ? `Fetched from ${who} · preparing it…` : "Almost there…")
        : [s.stage === "fetching" ? `Fetching from ${who}` : `Loading from ${who}`,
          s.total ? `${fmtSize(s.done)} of ${fmtSize(s.total)}` : fmtSize(s.done),
          s.rate ? fmtRate(s.rate) : "", s.left != null && s.left >= 1 ? `about ${fmtEta(s.left)} left` : ""].filter(Boolean).join(" · ");
      el.classList.toggle("indet", !s.total);
      bar.style.width = s.total ? Math.min(100, (s.done / s.total) * 100).toFixed(1) + "%" : "";
    } else {
      line = `Waiting for ${who}` + (secs >= 2 ? ` · ${Math.round(secs)} s` : "…");
      el.classList.add("indet"); bar.style.width = "";
    }
    txt.textContent = line;
    if (secs > 0.6) el.hidden = false;  // something quick shows nothing extra
  };
  const tick = async () => {
    if (stopped || !el.isConnected) return;
    let s = mine;
    if (!s) { try { s = await api("/api/opening?id=" + encodeURIComponent(m.id)); } catch { s = {}; } }
    if (stopped || !el.isConnected) return;
    paint(s || {});
    timer = setTimeout(tick, 400);
  };
  timer = setTimeout(tick, 300);
  return {
    stop() { stopped = true; clearTimeout(timer); el.remove(); },
    // a count the page has itself (PDF.js reports what it has loaded)
    local(done, total) {
      const now = performance.now();
      if (!mine) mine = { stage: "receiving", done: 0, total: 0, rate: 0, samples: [] };
      mine.samples.push([now, done]);
      while (mine.samples.length > 2 && now - mine.samples[0][0] > 3000) mine.samples.shift();
      const [a, b] = [mine.samples[0], mine.samples[mine.samples.length - 1]];
      mine.rate = b[0] > a[0] ? ((b[1] - a[1]) * 1000) / (b[0] - a[0]) : 0;
      mine.done = done; mine.total = total || m.size || 0;
      mine.left = mine.rate > 0 && mine.total ? (mine.total - done) / mine.rate : null;
    },
  };
}

// ---- audio: the gate player. A ring that fills as the track plays (seek by
// clicking or dragging it), the sound drawn as rays around it, nine chevrons
// that lock in as the track goes, and the usual buttons underneath.
const AP_ICONS = {
  play: '<svg viewBox="0 0 24 24"><path d="M8 5.5v13l10.5-6.5z" fill="currentColor"/></svg>',
  pause: '<svg viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>',
  prev: '<svg viewBox="0 0 24 24"><path d="M6 5v14"/><path d="M19 5.5v13L9.5 12z" fill="currentColor"/></svg>',
  next: '<svg viewBox="0 0 24 24"><path d="M18 5v14"/><path d="M5 5.5v13L14.5 12z" fill="currentColor"/></svg>',
  back: '<svg viewBox="0 0 24 24"><path d="M3.5 12a8.5 8.5 0 1 0 2.5-6"/><path d="M3.5 3.5V8H8"/><text x="12" y="15.2" text-anchor="middle" font-size="7.5" font-weight="700" fill="currentColor" stroke="none">10</text></svg>',
  fwd: '<svg viewBox="0 0 24 24"><path d="M20.5 12A8.5 8.5 0 1 1 18 6"/><path d="M20.5 3.5V8H16"/><text x="12" y="15.2" text-anchor="middle" font-size="7.5" font-weight="700" fill="currentColor" stroke="none">10</text></svg>',
  vol: '<svg viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4 4 0 0 1 0 6M18 6.5a7.5 7.5 0 0 1 0 11"/></svg>',
  mute: '<svg viewBox="0 0 24 24"><path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/></svg>',
};
let apCtx = null;  // one AudioContext for the page; browsers allow only a few
function fmtPlay(s) {
  if (!isFinite(s) || s < 0) s = 0;
  s = Math.floor(s);
  const h = Math.floor(s / 3600), mm = Math.floor(s / 60) % 60, ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(mm).padStart(2, "0")}:${ss}` : `${mm}:${ss}`;
}
function showAudio(m, stage) {
  const list = state.vList || state.media, n = list.length, many = n > 1;
  const btn = (k, label, cls = "") => `<button class="ap-btn ${cls}" data-ap="${k}" aria-label="${label}" title="${label}">${AP_ICONS[k === "toggle" ? "play" : k]}</button>`;
  stage.innerHTML = `<div class="ap" role="region" aria-label="Audio player">
    <div class="ap-viz"><canvas aria-hidden="true"></canvas>${btn("toggle", "Play", "ap-big")}</div>
    <p class="placard ap-kind">Audio${many ? ` · ${state.vIndex + 1} of ${n}` : ""}</p>
    <b class="ap-name">${esc(m.name)}</b>
    <div class="ap-seek"><span class="ap-t" data-t="cur">0:00</span><input type="range" class="ap-range" min="0" max="1000" step="1" value="0" aria-label="Position"><span class="ap-t" data-t="dur">–:––</span></div>
    <div class="ap-ctl">
      ${many ? btn("prev", "Previous") : ""}${btn("back", "Back 10 seconds")}${btn("toggle", "Play", "ap-main")}${btn("fwd", "Forward 10 seconds")}${many ? btn("next", "Next") : ""}
      <span class="ap-vol">${btn("vol", "Mute")}<input type="range" class="ap-range ap-vrange" min="0" max="100" step="1" aria-label="Volume"></span>
    </div>
    <audio preload="metadata" src="${fileUrl(m)}"></audio></div>`;
  const root = stage.querySelector(".ap"), a = root.querySelector("audio"), cv = root.querySelector("canvas");
  const seek = root.querySelector(".ap-range:not(.ap-vrange)"), vr = root.querySelector(".ap-vrange");
  const tCur = root.querySelector('[data-t="cur"]'), tDur = root.querySelector('[data-t="dur"]');
  const quiet = matchMedia("(prefers-reduced-motion: reduce)");
  let gone = false, raf = 0, dragging = false, seeking = false, hover = -1, ro = null;
  let src = null, an = null, bins = null;

  // volume, remembered on this device
  const v0 = Number(localGet("apVol"));
  a.volume = localGet("apVol") === null || !isFinite(v0) ? 1 : Math.max(0, Math.min(1, v0));
  a.muted = localGet("apMute") === "1";
  const paintVol = () => {
    vr.value = String(Math.round((a.muted ? 0 : a.volume) * 100));
    vr.style.setProperty("--p", vr.value + "%");
    const b = root.querySelector('[data-ap="vol"]');
    b.innerHTML = a.muted || a.volume === 0 ? AP_ICONS.mute : AP_ICONS.vol;
    b.setAttribute("aria-label", a.muted ? "Unmute" : "Mute"); b.title = b.getAttribute("aria-label");
  };
  paintVol();

  // the sound, for drawing. Same-origin file, so the analyser can read it.
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (AC) {
      apCtx = apCtx || new AC();
      src = apCtx.createMediaElementSource(a);
      an = apCtx.createAnalyser(); an.fftSize = 1024; an.smoothingTimeConstant = 0.78;
      src.connect(an); an.connect(apCtx.destination);
      bins = new Uint8Array(an.frequencyBinCount);
    }
  } catch { src = an = null; }

  const RAYS = 96, level = new Float32Array(RAYS);
  // a calm, fixed shape for reduced motion and before anything plays
  const still = Float32Array.from({ length: RAYS }, (_, i) => 0.18 + 0.14 * Math.abs(Math.sin(i * 0.37)) * Math.abs(Math.cos(i * 0.11)));
  let w = 0, h = 0, dpr = 1;
  const g = cv.getContext("2d");
  const size = () => {
    const r = cv.getBoundingClientRect();
    dpr = Math.min(2, window.devicePixelRatio || 1);
    w = Math.max(1, Math.round(r.width)); h = Math.max(1, Math.round(r.height));
    cv.width = w * dpr; cv.height = h * dpr;
    draw();
  };
  const geom = () => { const R = Math.min(w, h) * 0.3; return { cx: w / 2, cy: h / 2, R }; };
  const dur = () => (isFinite(a.duration) && a.duration > 0 ? a.duration : 0);
  function sample() {
    if (an && !a.paused) {
      an.getByteFrequencyData(bins);
      // log-spaced bands, mirrored so the ring is symmetric left and right
      const half = RAYS / 2, top = bins.length * 0.72;
      for (let i = 0; i < half; i++) {
        const lo = Math.floor(Math.pow(top, i / half)), hi = Math.max(lo + 1, Math.floor(Math.pow(top, (i + 1) / half)));
        let s = 0; for (let k = lo; k < hi; k++) s += bins[k];
        const v = Math.min(1, (s / (hi - lo)) / 255 * (1 + i / half * 0.9));
        level[i] = level[RAYS - 1 - i] = Math.max(v, level[i] * 0.9);
      }
    } else if (!an && !a.paused) {
      const t = a.currentTime;
      for (let i = 0; i < RAYS / 2; i++) { const v = 0.25 + 0.25 * Math.abs(Math.sin(t * 3 + i * 0.5) * Math.cos(t * 1.3 + i * 0.21)); level[i] = level[RAYS - 1 - i] = v; }
    } else {
      for (let i = 0; i < RAYS; i++) level[i] = level[i] * 0.9 + still[i] * 0.1;
    }
  }
  function draw() {
    if (!w) return;
    const { cx, cy, R } = geom(), d = dur(), f = d ? Math.min(1, a.currentTime / d) : 0;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const lv = quiet.matches ? still : level, TAU = Math.PI * 2, start = -Math.PI / 2;
    // rays: the sound, around the outside of the gate
    g.lineCap = "round";
    g.lineWidth = Math.max(1.5, R * 0.022);
    for (let i = 0; i < RAYS; i++) {
      const ang = start + (i + 0.5) / RAYS * TAU, len = R * (0.06 + lv[i] * 0.55);
      const lit = (i + 0.5) / RAYS <= f;
      g.strokeStyle = lit ? `rgba(127,176,255,${0.45 + lv[i] * 0.55})` : `rgba(232,239,255,${0.12 + lv[i] * 0.3})`;
      const r0 = R * 1.16;
      g.beginPath();
      g.moveTo(cx + Math.cos(ang) * r0, cy + Math.sin(ang) * r0);
      g.lineTo(cx + Math.cos(ang) * (r0 + len), cy + Math.sin(ang) * (r0 + len));
      g.stroke();
    }
    // the gate: track, then the progress arc
    const ring = Math.max(4, R * 0.075);
    g.lineCap = "butt";
    g.lineWidth = ring;
    g.strokeStyle = "rgba(232,239,255,.12)";
    g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.stroke();
    if (f > 0) {
      const grad = g.createLinearGradient(cx - R, cy - R, cx + R, cy + R);
      grad.addColorStop(0, "#2b7fff"); grad.addColorStop(1, "#7fb0ff");
      g.strokeStyle = grad; g.lineCap = "round";
      g.beginPath(); g.arc(cx, cy, R, start, start + f * TAU); g.stroke();
    }
    // nine chevrons that lock in as the track plays
    for (let k = 0; k < 9; k++) {
      const ang = start + k / 9 * TAU, on = f > 0 && f >= k / 9;
      const px = cx + Math.cos(ang) * (R + ring * 0.2), py = cy + Math.sin(ang) * (R + ring * 0.2), s = ring * 0.95;
      g.save(); g.translate(px, py); g.rotate(ang + Math.PI / 2);
      g.fillStyle = on ? "#f5b301" : "rgba(232,239,255,.28)";
      g.beginPath(); g.moveTo(-s, -s * 0.9); g.lineTo(0, s * 0.35); g.lineTo(s, -s * 0.9); g.lineTo(s * 0.55, -s * 0.9); g.lineTo(0, -s * 0.25); g.lineTo(-s * 0.55, -s * 0.9); g.closePath(); g.fill();
      g.restore();
    }
    // the knob where the track is now, and a marker where the pointer would seek to
    if (d) {
      const ang = start + f * TAU;
      g.fillStyle = "#e8efff";
      g.beginPath(); g.arc(cx + Math.cos(ang) * R, cy + Math.sin(ang) * R, ring * 0.85, 0, TAU); g.fill();
    }
    if (hover >= 0 && d) {
      const ang = start + hover * TAU;
      g.strokeStyle = "rgba(232,239,255,.7)"; g.lineWidth = 2;
      g.beginPath(); g.arc(cx + Math.cos(ang) * R, cy + Math.sin(ang) * R, ring * 1.1, 0, TAU); g.stroke();
      g.fillStyle = "#e8efff"; g.font = "600 12px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"; g.textAlign = "center";
      const lx = cx + Math.cos(ang) * (R - ring * 3.2), ly = cy + Math.sin(ang) * (R - ring * 3.2) + 4;
      g.fillText(fmtPlay(hover * d), lx, ly);
    }
  }
  function loop() {
    raf = 0;
    if (gone) return;
    sample(); draw();
    // keep drawing while playing, and for a moment after, so the rays settle
    if (!quiet.matches && (!a.paused || level.some((x, i) => Math.abs(x - still[i]) > 0.01))) raf = requestAnimationFrame(loop);
  }
  const kick = () => { if (!raf && !gone) raf = requestAnimationFrame(loop); };

  // text, slider and buttons follow the audio element
  const paintTime = () => {
    const d = dur();
    tCur.textContent = fmtPlay(a.currentTime);
    tDur.textContent = d ? fmtPlay(d) : "–:––";
    if (!seeking) seek.value = String(d ? Math.round(a.currentTime / d * 1000) : 0);
    seek.style.setProperty("--p", seek.value / 10 + "%");
    seek.setAttribute("aria-valuetext", `${fmtPlay(a.currentTime)} of ${d ? fmtPlay(d) : "unknown"}`);
    if (quiet.matches || a.paused) draw();
  };
  const paintPlay = () => {
    for (const b of root.querySelectorAll('[data-ap="toggle"]')) {
      b.innerHTML = a.paused ? AP_ICONS.play : AP_ICONS.pause;
      b.setAttribute("aria-label", a.paused ? "Play" : "Pause"); b.title = b.getAttribute("aria-label");
    }
    root.classList.toggle("is-playing", !a.paused);
    if ("mediaSession" in navigator) navigator.mediaSession.playbackState = a.paused ? "paused" : "playing";
  };
  const play = () => { if (apCtx && apCtx.state === "suspended") apCtx.resume().catch(() => {}); return a.play().catch(() => paintPlay()); };
  const toggle = () => (a.paused ? play() : a.pause());
  const skip = (s) => { const d = dur(); a.currentTime = Math.max(0, Math.min(d || Infinity, a.currentTime + s)); paintTime(); };
  const go = (k) => {
    if (k === "toggle") toggle();
    else if (k === "back") skip(-10);
    else if (k === "fwd") skip(10);
    else if (k === "prev") { if (a.currentTime > 3) { a.currentTime = 0; paintTime(); } else showMedia(state.vIndex - 1); }
    else if (k === "next") showMedia(state.vIndex + 1);
    else if (k === "vol") { a.muted = !a.muted; if (!a.muted && a.volume === 0) a.volume = 0.6; }
  };
  root.addEventListener("click", (e) => { const b = e.target.closest("[data-ap]"); if (b) go(b.dataset.ap); });
  a.addEventListener("play", () => { paintPlay(); kick(); });
  a.addEventListener("pause", () => { paintPlay(); kick(); });
  a.addEventListener("timeupdate", paintTime);
  a.addEventListener("durationchange", paintTime);
  a.addEventListener("loadedmetadata", paintTime);
  a.addEventListener("volumechange", () => { paintVol(); localSet("apVol", String(a.volume)); localSet("apMute", a.muted ? "1" : "0"); });
  a.addEventListener("ended", () => {
    // straight on to the next track, if the next thing in the folder is one
    const nx = list[state.vIndex + 1];
    if (nx && viewKind(nx) === "audio") showMedia(state.vIndex + 1);
  });
  a.addEventListener("error", () => { if (vStill(m)) showNoPreview(m, stage, "This browser can't play this audio file. Save it to play it in an app."); });
  seek.addEventListener("input", () => { seeking = true; const d = dur(); if (d) { tCur.textContent = fmtPlay(seek.value / 1000 * d); seek.style.setProperty("--p", seek.value / 10 + "%"); } });
  seek.addEventListener("change", () => { const d = dur(); if (d) a.currentTime = seek.value / 1000 * d; seeking = false; paintTime(); });
  vr.addEventListener("input", () => { a.volume = vr.value / 100; a.muted = a.volume === 0; });

  // the ring itself is a seek control: click or drag around it
  const frac = (e) => {
    const r = cv.getBoundingClientRect(), { cx, cy, R } = geom(), x = e.clientX - r.left - cx, y = e.clientY - r.top - cy;
    const dist = Math.hypot(x, y);
    if (dist < R * 0.62 || dist > R * 1.85) return -1;
    return ((Math.atan2(y, x) + Math.PI / 2 + Math.PI * 2) % (Math.PI * 2)) / (Math.PI * 2);
  };
  cv.addEventListener("pointerdown", (e) => {
    const f = frac(e); if (f < 0 || !dur()) return;
    dragging = true; cv.setPointerCapture(e.pointerId); a.currentTime = f * dur(); hover = f; paintTime(); e.preventDefault();
  });
  cv.addEventListener("pointermove", (e) => {
    const f = dragging ? (frac(e) < 0 ? hover : frac(e)) : frac(e);
    cv.classList.toggle("is-seek", f >= 0);
    hover = e.pointerType === "touch" && !dragging ? -1 : f;
    if (dragging && f >= 0) a.currentTime = f * dur();
    paintTime();
  });
  const up = () => { dragging = false; };
  cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
  cv.addEventListener("pointerleave", () => { if (!dragging) { hover = -1; paintTime(); } });

  // Space or K plays and pauses, M mutes, J and L skip 10 seconds
  const onKey = (e) => {
    if ($("#viewer").hidden || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!$("#sheet").hidden || !$("#dialog").hidden || !$("#cmdk").hidden || (e.target.closest && e.target.closest("input, textarea, select"))) return;
    const k = e.key.toLowerCase();
    if ((k === " " && !e.target.closest("button, a")) || k === "k") { e.preventDefault(); toggle(); }
    else if (k === "m") go("vol");
    else if (k === "j") skip(-10);
    else if (k === "l") skip(10);
  };
  document.addEventListener("keydown", onKey);

  // the phone's lock screen and the keyboard's media keys
  if ("mediaSession" in navigator) {
    try {
      navigator.mediaSession.metadata = new MediaMetadata({ title: m.name.replace(/\.[^.]+$/, ""), album: "Stargate" });
      const set = (k, fn) => { try { navigator.mediaSession.setActionHandler(k, fn); } catch { /* not offered here */ } };
      set("play", play); set("pause", () => a.pause());
      set("seekbackward", () => skip(-10)); set("seekforward", () => skip(10));
      set("previoustrack", many ? () => go("prev") : null); set("nexttrack", many ? () => go("next") : null);
      set("seekto", (d) => { if (d && isFinite(d.seekTime)) { a.currentTime = d.seekTime; paintTime(); } });
    } catch { /* fine without */ }
  }

  if (window.ResizeObserver) { ro = new ResizeObserver(size); ro.observe(cv); }
  size();
  paintPlay();
  play();
  state.vClean = () => {
    gone = true;
    if (raf) cancelAnimationFrame(raf);
    if (ro) ro.disconnect();
    document.removeEventListener("keydown", onKey);
    a.pause(); a.removeAttribute("src"); a.load();
    try { if (src) src.disconnect(); if (an) an.disconnect(); } catch { /* already gone */ }
    if ("mediaSession" in navigator) {
      try { navigator.mediaSession.metadata = null; navigator.mediaSession.playbackState = "none"; } catch { /* fine */ }
      for (const k of ["play", "pause", "seekbackward", "seekforward", "previoustrack", "nexttrack", "seekto"]) { try { navigator.mediaSession.setActionHandler(k, null); } catch { /* fine */ } }
    }
  };
}

// ---- video. If this browser can't play it, say so and offer Save.
function showVideo(m, stage) {
  stage.innerHTML = `<video src="${fileUrl(m)}" controls playsinline autoplay preload="metadata"></video>`;
  const v = stage.querySelector("video");
  let failed = false;
  const fail = () => {
    if (failed || !vStill(m)) return;
    failed = true; v.pause(); v.removeAttribute("src"); v.load();
    showNoPreview(m, stage, "This browser can't play this video. Save it to play it in an app on this device, such as VLC.");
  };
  v.addEventListener("error", fail);
  // Some browsers play the sound of a video they can't decode, with a black picture.
  v.addEventListener("loadedmetadata", () => { if (!v.videoWidth && !v.videoHeight) fail(); });
  state.vClean = () => { v.pause(); v.removeAttribute("src"); v.load(); };
}

// ---- text, tables, documents, ZIP listings (read on the computer holding the file)
async function showData(m, stage) {
  vLoading(stage, "", m);
  let v;
  try { v = await api("/v/" + encodeURIComponent(m.id)); }
  catch (err) { if (vStill(m)) showNoPreview(m, stage, "Couldn't open a preview: " + err.message); return; }
  if (!vStill(m)) return;
  if (v.kind === "text") return showText(m, v, stage);
  if (v.kind === "table") return showTable(m, v, stage);
  if (v.kind === "doc") return showDoc(m, v, stage);
  if (v.kind === "zip") return showZip(m, v, stage);
  showNoPreview(m, stage, v.why);
}
function vDoc(stage, tools, body, cls) {
  stage.innerHTML = `<div class="v-doc ${cls || ""}">${tools ? `<div class="v-tools">${tools}</div>` : ""}<div class="v-body">${body}</div></div>`;
  return stage.querySelector(".v-doc");
}
function showText(m, v, stage) {
  const md = v.markdown;
  let mode = md ? "formatted" : "source", wrap = localGet("vWrap") === "1";
  const note = v.truncated ? `<span class="v-note">Showing the first ${fmtSize(v.text.length)} of ${fmtSize(v.size)}</span>` : "";
  const paint = () => {
    const tools = (md ? `<div class="seg" role="tablist"><button data-mode="formatted" class="${mode === "formatted" ? "on" : ""}">Formatted</button><button data-mode="source" class="${mode === "source" ? "on" : ""}">Source</button></div>` : "")
      + (mode === "source" ? `<label class="menu-check v-wrap"><span class="switch"><input type="checkbox" id="vWrap"${wrap ? " checked" : ""}><span></span></span>Wrap lines</label>` : "")
      + `<span class="grow"></span>${note}${isEditable(m) && writable(m.share) && !v.truncated ? `<button class="btn small" data-edit>${ICONS.pencil}Edit</button>` : ""}<button class="btn small" data-copy>${ICONS.copyTo}Copy text</button>`;
    let body;
    if (mode === "formatted") body = `<article class="md">${mdRender(v.text)}</article>`;
    else {
      const lines = v.text.split("\n");
      if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
      body = `<div class="v-code${wrap ? " wrap" : ""}"><pre class="ln" aria-hidden="true"></pre><pre class="tx"></pre></div>`;
      setTimeout(() => {
        const box = stage.querySelector(".v-code"); if (!box) return;
        box.querySelector(".ln").textContent = lines.map((_, i) => i + 1).join("\n");
        box.querySelector(".tx").textContent = lines.join("\n");
      });
    }
    const doc = vDoc(stage, tools, body, mode === "formatted" ? "v-prose" : "v-src");
    doc.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => { mode = b.dataset.mode; paint(); }));
    const w = doc.querySelector("#vWrap"); if (w) w.addEventListener("change", () => { wrap = w.checked; localSet("vWrap", wrap ? "1" : "0"); paint(); });
    const eb = doc.querySelector("[data-edit]"); if (eb) eb.addEventListener("click", () => openEditor(m));
    doc.querySelector("[data-copy]").addEventListener("click", () => navigator.clipboard.writeText(v.text).then(() => toast("Copied", { type: "success" }), () => toast("Couldn't copy")));
  };
  paint();
}
// Markdown, drawn safely: everything is escaped first, links only to http(s)
// and mail, and pictures shown as their caption (the page loads nothing from outside).
function mdInline(t) {
  const keep = [];
  const hold = (h) => "\u0001" + (keep.push(h) - 1) + "\u0001";
  t = t.replace(/`([^`]+)`/g, (_, c) => hold(`<code>${esc(c)}</code>`));
  t = esc(t);
  t = t.replace(/!\[([^\]]*)\]\(([^)\s]*)[^)]*\)/g, (_, a) => hold(`<span class="md-img">${ICONS.photo}${a || "picture"}</span>`));
  t = t.replace(/\[([^\]]+)\]\(([^)\s]+)[^)]*\)/g, (_, label, href) => {
    const u = href.replace(/&amp;/g, "&");
    return /^(https?:|mailto:)/i.test(u) ? hold(`<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${label}</a>`) : label;
  });
  t = t.replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_, a, b) => `<strong>${a || b}</strong>`);
  t = t.replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>").replace(/(^|\W)_([^_\s][^_]*)_(?=\W|$)/g, "$1<em>$2</em>");
  t = t.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  return t.replace(/\u0001(\d+)\u0001/g, (_, i) => keep[+i]);
}
function mdRender(src) {
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  let out = "", i = 0, para = [];
  const flush = () => { if (para.length) { out += `<p>${mdInline(para.join(" "))}</p>`; para = []; } };
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  while (i < lines.length) {
    const l = lines[i];
    let m;
    if ((m = /^\s*(```|~~~)\s*([\w+-]*)/.exec(l))) {
      flush();
      const fence = m[1], body = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence)) body.push(lines[i++]);
      i++;
      out += `<pre><code>${esc(body.join("\n"))}</code></pre>`;
      continue;
    }
    if (!l.trim()) { flush(); i++; continue; }
    if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(l))) { flush(); const h = Math.min(6, m[1].length + 1); out += `<h${h}>${mdInline(m[2])}</h${h}>`; i++; continue; }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flush(); out += "<hr>"; i++; continue; }
    if (/^\s*>/.test(l)) {
      flush();
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      out += `<blockquote>${mdRender(q.join("\n"))}</blockquote>`;
      continue;
    }
    if (l.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      flush();
      const head = cells(l);
      i += 2;
      let rows = "";
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows += `<tr>${cells(lines[i++]).map((c) => `<td>${mdInline(c)}</td>`).join("")}</tr>`;
      out += `<div class="md-table"><table><thead><tr>${head.map((c) => `<th>${mdInline(c)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table></div>`;
      continue;
    }
    if ((m = /^(\s*)([-*+]|\d+[.)])\s+/.exec(l))) {
      flush();
      const ordered = /\d/.test(m[2]);
      let items = "";
      while (i < lines.length && (m = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/.exec(lines[i]))) {
        let text = m[3];
        const box = /^\[( |x|X)\]\s+/.exec(text);
        if (box) text = text.slice(box[0].length);
        const sub = m[1].length >= 2 ? " class=\"sub\"" : "";
        items += `<li${sub}>${box ? `<span class="md-box${box[1] === " " ? "" : " on"}"></span>` : ""}${mdInline(text)}</li>`;
        i++;
        while (i < lines.length && lines[i].trim() && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) items = items.replace(/<\/li>$/, " " + mdInline(lines[i++].trim()) + "</li>");
      }
      out += ordered ? `<ol>${items}</ol>` : `<ul>${items}</ul>`;
      continue;
    }
    para.push(l.trim());
    i++;
  }
  flush();
  return out;
}
function colName(i) { let s = ""; i++; while (i > 0) { const r = (i - 1) % 26; s = String.fromCharCode(65 + r) + s; i = Math.floor((i - 1) / 26); } return s; }
function showTable(m, v, stage) {
  const sheets = v.sheets.length ? v.sheets : [{ name: m.name, rows: [], truncated: false }];
  let cur = 0;
  const STEP = 400;
  const paint = () => {
    const sh = sheets[cur];
    const width = sh.rows.reduce((w, r) => Math.max(w, r.length), 0);
    let shown = Math.min(STEP, sh.rows.length);
    const tabs = sheets.length > 1 ? `<div class="v-sheets" role="tablist">${sheets.map((x, i) => `<button role="tab" data-sheet="${i}" class="${i === cur ? "on" : ""}">${esc(x.name)}</button>`).join("")}</div>` : "";
    const tools = `${tabs}<span class="grow"></span><span class="v-note num">${sh.rows.length.toLocaleString()} row${sh.rows.length === 1 ? "" : "s"} · ${width} column${width === 1 ? "" : "s"}${sh.truncated ? " (first " + sh.rows.length.toLocaleString() + " shown)" : ""}</span>`;
    const head = `<thead><tr><th class="rn"></th>${Array.from({ length: width }, (_, i) => `<th>${colName(i)}</th>`).join("")}</tr></thead>`;
    const rowsHtml = (a, b) => sh.rows.slice(a, b).map((r, k) => `<tr><th class="rn num">${a + k + 1}</th>${Array.from({ length: width }, (_, j) => {
      const c = r[j] === undefined ? "" : r[j];
      return `<td${/^-?[\d.,]+%?$/.test(c) ? ' class="num"' : ""}>${esc(c)}</td>`;
    }).join("")}</tr>`).join("");
    const body = sh.rows.length ? `<div class="v-grid"><table>${head}<tbody>${rowsHtml(0, shown)}</tbody></table></div>${shown < sh.rows.length ? `<button class="btn v-more" data-more>Show more rows</button>` : ""}`
      : `<div class="v-empty">This sheet is empty.</div>`;
    const doc = vDoc(stage, tools, body, "v-tablev");
    doc.querySelectorAll("[data-sheet]").forEach((b) => b.addEventListener("click", () => { cur = +b.dataset.sheet; paint(); }));
    const more = doc.querySelector("[data-more]");
    if (more) more.addEventListener("click", () => {
      const next = Math.min(shown + STEP * 3, sh.rows.length);
      doc.querySelector("tbody").insertAdjacentHTML("beforeend", rowsHtml(shown, next));
      shown = next;
      if (shown >= sh.rows.length) more.remove();
    });
  };
  paint();
}
function showDoc(m, v, stage) {
  const src = (n) => `/v/${encodeURIComponent(m.id)}?part=${n}`;
  let html = "", list = "";
  const endList = () => { if (list) { html += `<ul>${list}</ul>`; list = ""; } };
  for (const b of v.blocks) {
    if (b.t === "li") { list += `<li>${esc(b.x)}</li>`; continue; }
    endList();
    if (b.t === "h") { const h = Math.min(5, Math.max(2, (b.l || 1) + 1)); html += `<h${h}>${esc(b.x)}</h${h}>`; }
    else if (b.t === "p") html += `<p>${esc(b.x).replace(/\n/g, "<br>").replace(/\t/g, " ")}</p>`;
    else if (b.t === "img") html += `<figure><img loading="lazy" alt="" src="${src(b.n)}"></figure>`;
    else if (b.t === "table") html += `<div class="md-table"><table><tbody>${b.rows.map((r) => `<tr>${r.map((c) => `<td>${esc(c).replace(/\n/g, "<br>")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  endList();
  const ext = (/\.([^.]+)$/.exec(m.name) || [])[1] || "";
  const tools = `<span class="v-note">${ICONS.info}The words and pictures, without the original layout. Save it to see it exactly as made.</span><span class="grow"></span>`;
  vDoc(stage, tools, html ? `<article class="md doc-${esc(ext.toLowerCase())}">${html}</article>` : `<div class="v-empty">No text in this document.</div>`, "v-prose");
  stage.querySelectorAll("figure img").forEach((im) => im.addEventListener("error", () => im.closest("figure").remove()));
}
function showZip(m, v, stage) {
  const tools = `<span class="v-note num">${v.count.toLocaleString()} item${v.count === 1 ? "" : "s"} · ${fmtSize(v.unpacked)} unpacked · ${fmtSize(m.size)} packed${v.truncated ? ` · first ${v.entries.length.toLocaleString()} shown` : ""}</span>
    <span class="grow"></span>${v.entries.some((e) => e.locked) ? `<span class="badge secondary">Password protected</span>` : ""}`;
  const row = (e) => {
    const parts = e.name.replace(/\/$/, "").split("/"), nm = parts.pop();
    const k = e.dir ? "folder" : kindOf(nm);
    return `<tr><td class="z-name">${e.dir ? ICONS.folder : ICONS[KIND_ICON[k]] || ICONS.file}<span>${parts.length ? `<span class="z-dir">${esc(parts.join("/"))}/</span>` : ""}${esc(nm)}</span></td>
      <td class="num">${e.dir ? "" : fmtSize(e.size)}</td><td class="num z-date">${esc(e.date)}</td></tr>`;
  };
  const entries = v.entries.slice().sort((x, y) => NAME_CMP_CASE(x.name, y.name));
  const body = entries.length ? `<div class="v-grid z-list"><table><thead><tr><th>Name</th><th class="num">Size</th><th class="z-date">Modified</th></tr></thead><tbody>${entries.map(row).join("")}</tbody></table></div>`
    : `<div class="v-empty">This ZIP is empty.</div>`;
  vDoc(stage, tools, body, "v-zip");
}

// ---- PDF (pdf.js, loaded the first time a PDF is opened)
let pdfjsLib = null;
async function loadPdfJs() {
  if (!pdfjsLib) {
    pdfjsLib = await import("/vendor/pdfjs/pdf.min.mjs");
    pdfjsLib.GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.mjs";
  }
  return pdfjsLib;
}
async function showPdf(m, stage) {
  const prog = vLoading(stage, "Opening PDF…", m);
  // From Drive, the PDF comes in one go. In pieces (PDF.js's usual
  // way), every piece was a new download started from scratch at Google.
  const dev = isRemote(m.share) ? deviceOf(m.share) : null;
  const whole = !!(dev && dev.kind === "cloud");
  let lib, doc, task;
  let gone = false, observer = null, zoom = 1;
  state.vClean = () => { gone = true; if (observer) observer.disconnect(); if (task) task.destroy(); };
  try {
    lib = await loadPdfJs();
    if (gone) return;
    task = lib.getDocument({
      url: fileUrl(m), isEvalSupported: false, enableXfa: false, withCredentials: true,
      cMapUrl: "/vendor/pdfjs/cmaps/", cMapPacked: true, standardFontDataUrl: "/vendor/pdfjs/standard_fonts/",
      wasmUrl: "/vendor/pdfjs/wasm/", iccUrl: "/vendor/pdfjs/iccs/", rangeChunkSize: 1 << 20,
      disableRange: whole,
    });
    task.onProgress = (p) => { if (p && p.loaded) prog.local(p.loaded, p.total); };
    task.onPassword = () => { gone = true; task.destroy(); if (vStill(m)) showNoPreview(m, stage, "This PDF is password protected. Save it to open it in an app."); };
    doc = await task.promise;
  } catch (err) {
    if (!gone && vStill(m)) showNoPreview(m, stage, "Couldn't open this PDF" + (err && err.message ? ` (${err.message})` : "") + ".");
    return;
  }
  if (gone) return;
  const first = await doc.getPage(1);
  const base = first.getViewport({ scale: 1 });
  const tools = `<button class="icon-btn" data-z="-1" aria-label="Zoom out">−</button><span class="num v-zoom">100%</span><button class="icon-btn" data-z="1" aria-label="Zoom in">+</button>
    <button class="btn small ghost" data-z="0">Fit width</button><span class="grow"></span><span class="v-note num v-pageno">Page 1 of ${doc.numPages}</span>`;
  const d = vDoc(stage, tools, `<div class="v-pages"></div>`, "v-pdf");
  const pagesBox = d.querySelector(".v-pages"), body = d.querySelector(".v-body");
  const fitW = () => Math.max(200, Math.min(body.clientWidth - 32, 1100));
  const pages = [];
  for (let i = 1; i <= doc.numPages; i++) {
    const el = document.createElement("div");
    el.className = "v-page"; el.dataset.n = i;
    pagesBox.appendChild(el); pages.push(el);
  }
  const rendered = new Map();
  const layout = () => {
    const w = fitW() * zoom;
    d.querySelector(".v-zoom").textContent = Math.round(w / base.width * 100) + "%";
    for (const el of pages) { el.style.width = w + "px"; el.style.height = (w * base.height / base.width) + "px"; }
    rendered.clear();
    pages.forEach((el) => { el.innerHTML = ""; });
  };
  const draw = async (el) => {
    const n = +el.dataset.n;
    const w = parseFloat(el.style.width);
    if (rendered.get(n) === w) return;
    rendered.set(n, w);
    const page = n === 1 ? first : await doc.getPage(n);
    if (gone) return;
    const vp1 = page.getViewport({ scale: 1 });
    const scale = w / vp1.width, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const vp = page.getViewport({ scale: scale * dpr });
    const c = document.createElement("canvas");
    c.width = Math.floor(vp.width); c.height = Math.floor(vp.height);
    el.style.height = (w * vp1.height / vp1.width) + "px";
    try { await page.render({ canvasContext: c.getContext("2d"), viewport: vp, canvas: c }).promise; }
    catch { rendered.delete(n); return; }
    if (gone || rendered.get(n) !== w) return;
    el.replaceChildren(c);
  };
  layout();
  observer = new IntersectionObserver((ents) => {
    for (const e of ents) if (e.isIntersecting) draw(e.target);
    const vis = ents.filter((e) => e.isIntersecting).map((e) => +e.target.dataset.n);
    if (vis.length) d.querySelector(".v-pageno").textContent = `Page ${Math.min(...vis)} of ${doc.numPages}`;
  }, { root: body, rootMargin: "600px 0px" });
  pages.forEach((el) => observer.observe(el));
  body.addEventListener("scroll", () => {
    const top = body.scrollTop + 40;
    const cur = pages.find((el) => el.offsetTop + el.offsetHeight > top);
    if (cur) d.querySelector(".v-pageno").textContent = `Page ${cur.dataset.n} of ${doc.numPages}`;
  }, { passive: true });
  d.querySelectorAll("[data-z]").forEach((b) => b.addEventListener("click", () => {
    const z = +b.dataset.z;
    zoom = z === 0 ? 1 : Math.max(0.4, Math.min(4, zoom * (z > 0 ? 1.25 : 0.8)));
    layout();
    pages.forEach((el) => { observer.unobserve(el); observer.observe(el); });
  }));
  $("#vMeta").textContent = [`${doc.numPages} page${doc.numPages === 1 ? "" : "s"}`, ...vMetaBase(m)].join(" · ");
}

$("#vFull").addEventListener("click", () => {
  const m = vCurrent(), img = $("#vStage img");
  if (!m || !img) return;
  $("#vFull").textContent = "Loading original…";
  const t0 = performance.now(), full = new Image();
  full.onload = () => {
    $("#vFull").textContent = "Full resolution"; $("#vFull").hidden = true;
    if (vCurrent() !== m) return;
    img.src = full.src;
    const s = (performance.now() - t0) / 1000;
    $("#vMeta").textContent = `Original · ${fmtSize(m.size)} in ${s.toFixed(1)} s (${fmtRate(m.size / Math.max(s, 0.01))})`;
  };
  full.onerror = () => { $("#vFull").textContent = "Full resolution"; toast("Couldn't load the original."); };
  full.src = fileUrl(m);
});
$("#vClose").addEventListener("click", () => closeViewer());
// Clicking anywhere outside the photo, video or document closes the viewer.
function vBackdrop(t) {
  return t === $("#viewer") || t === $("#vStage") || t.classList.contains("v-zoom-box") || t.classList.contains("viewer-top") || t.classList.contains("viewer-bottom")
    || t.classList.contains("v-title") || t.classList.contains("v-loading");
}
// Only a click that both starts and ends beside the file closes the
// viewer, for every kind of file, so selecting text in a document or dragging
// on a video and letting go in the margin doesn't close it. The browser's own
// "drag this picture or video elsewhere" is off inside the viewer.
let vDownOnBackdrop = false;
$("#viewer").addEventListener("pointerdown", (e) => { vDownOnBackdrop = vBackdrop(e.target); }, true);
$("#viewer").addEventListener("dragstart", (e) => { if (e.target.closest && !e.target.closest(".v-doc")) e.preventDefault(); });
$("#viewer").addEventListener("click", (e) => {
  if (lastPointer !== "mouse" || e.button !== 0) return;
  if (state.vDragged && Date.now() - state.vDragged < 400) return;  // the end of a drag isn't a click
  if (vBackdrop(e.target) && vDownOnBackdrop) closeViewer();
});
$("#vPrev").addEventListener("click", () => showMedia(state.vIndex - 1));
$("#vNext").addEventListener("click", () => showMedia(state.vIndex + 1));
$("#vShare").addEventListener("click", () => shareFiles([vCurrent()]));
$("#vInfo").addEventListener("click", () => showInfo(vCurrent()));
$("#vFav").addEventListener("click", () => { const m = vCurrent(); setFav([m], !isFav(m)).then(() => viewerExtras(m, viewKind(m))); });
$("#vRotL").addEventListener("click", () => rotateCurrent("left"));
$("#vRotR").addEventListener("click", () => rotateCurrent("right"));
$("#vFolder").addEventListener("click", () => showInFolder(vCurrent()));
document.addEventListener("keydown", (e) => {
  if ($("#viewer").hidden) return;
  if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && e.target.closest && e.target.closest("input, select, textarea, audio, video, .v-grid, .v-code, .ap-range")) return;
  if (e.key === "ArrowLeft") showMedia(state.vIndex - 1);
  else if (e.key === "ArrowRight") showMedia(state.vIndex + 1);
  else if (e.key === "Escape") closeViewer();
});
// The mouse swipes videos and file cards too, as it does photos (whose
// drag is in imageZoom): from beside a card, or anywhere on a video above its
// controls (a video fills the stage, so beside the picture is the video). Not
// on a document's text, where dragging selects.
(() => {
  const st = $("#vStage");
  let d = null;
  const CONTROLS = 72;  // the video's own control bar along its bottom
  st.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "touch" || e.button !== 0) return;
    const t = e.target, vid = t.tagName === "VIDEO" && t.parentElement === st;
    if (t !== st && !(vid && e.clientY < t.getBoundingClientRect().bottom - CONTROLS)) return;
    d = { x: e.clientX, y: e.clientY, id: e.pointerId, moved: false, el: st.firstElementChild };
  });
  st.addEventListener("pointermove", (e) => {
    if (!d || e.pointerId !== d.id) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.abs(dx) + Math.abs(dy) > 4) { d.moved = true; try { st.setPointerCapture(e.pointerId); } catch {} }
    if (d.moved && d.el) d.el.style.transform = `translateX(${dx}px)`;
  });
  const up = (e) => {
    if (!d || e.pointerId !== d.id) return;
    const g = d; d = null;
    if (g.el) g.el.style.transform = "";
    if (!g.moved) return;
    state.vDragged = Date.now();  // the click that ends a drag neither closes nor plays
    const dx = e.clientX - g.x, dy = e.clientY - g.y;
    if (e.type === "pointerup" && Math.abs(dx) > Math.min(160, st.clientWidth / 6) && Math.abs(dx) > Math.abs(dy) * 1.5
      && state.vList && state.vList.length > 1) showMedia(state.vIndex + (dx < 0 ? 1 : -1));
  };
  st.addEventListener("pointerup", up);
  st.addEventListener("pointercancel", up);
  st.addEventListener("click", (e) => { if (state.vDragged && Date.now() - state.vDragged < 400) { e.preventDefault(); e.stopPropagation(); } }, true);
})();
(() => {
  let x0 = null, y0 = null, multi = false;
  const st = $("#vStage");
  st.addEventListener("touchstart", (e) => { multi = e.touches.length > 1; x0 = e.touches[0].clientX; y0 = e.touches[0].clientY; }, { passive: true });
  st.addEventListener("touchend", (e) => {
    if (x0 === null || multi) return;
    if (state.vTapEaten && Date.now() - state.vTapEaten < 400) { x0 = null; state.vTapEaten = 0; return; }  // the second tap of a double-tap
    if (e.target.closest(".v-doc, .ap")) { x0 = null; return; }  // documents scroll sideways; the player has its own controls
    if (window.visualViewport && window.visualViewport.scale > 1.05) return;
    if (state.vZoomed && state.vZoomed()) { x0 = null; return; }
    const dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
    x0 = null;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) showMedia(state.vIndex + (dx < 0 ? 1 : -1));
    else if (dy > 120 && Math.abs(dy) > Math.abs(dx) * 1.5) closeViewer();
    else if (Math.abs(dx) < 12 && Math.abs(dy) < 12 && !e.target.closest("video, audio, button, a, .v-card, .v-doc")) {
      // Tap zones match the swipe: left third back, right third forward
      const x = e.changedTouches[0].clientX, w = st.clientWidth || innerWidth, on = e.target;
      // On a photo, wait to see whether a second tap makes it a double-tap (zoom)
      const photo = !!on.closest(".v-zoom-box");
      const act = () => {
        if ($("#viewer").hidden) return;
        if (x < w / 3) showMedia(state.vIndex - 1);
        else if (x > w * 2 / 3) showMedia(state.vIndex + 1);
        else if (on === st) closeViewer();  // a tap beside the picture closes
      };
      clearTimeout(state.vTapTimer);
      if (photo) state.vTapTimer = setTimeout(act, DOUBLE_TAP_MS); else act();
    }
  }, { passive: true });
})();

/* ------------------------------------------------------------ transfers */

// Everything moving through the hub shows up here: uploads from this device
// (sent in checked 8 MB pieces that resume after a dropped connection) and
// copy/move jobs that run on the hub itself (queued, optionally scheduled).
// Speed is a moving average of the last few seconds; time left = bytes left / speed.
const XFER_PARALLEL = 3;   // a few at once fills Wi-Fi better than one
const PIECE = 8 * 1024 * 1024;
const xfer = {
  items: [], batch: [], queue: [], running: 0, seq: 0,
  speed: 0, peak: 0, samples: [], lastBytes: 0, lastT: 0, timer: null,
  collapsed: localGet("dockCollapsed") === "1", dismissed: false,
  jobs: [], jobTimer: null, jobSeen: new Map(),
  // Files arriving from other devices (a phone's camera backup, another browser)
  incoming: [], inSeen: new Map(),
  liveJobs() { return this.jobs.filter((j) => j.status === "running" || j.status === "queued"); },
  liveIn() { return this.incoming.filter((a) => a.status !== "done"); },
  active() { return this.batch.filter(isLive).length + this.liveJobs().length + this.liveIn().length; },
  bytes() {
    let done = 0, total = 0;
    for (const i of this.batch) if (!i.indeterminate) { done += i.loaded; total += i.size; }
    for (const j of this.liveJobs()) { done += j.bytes_done; total += Math.max(j.bytes_total, j.bytes_done); }
    for (const a of this.liveIn()) { done += a.bytes_done; total += Math.max(a.bytes_total, a.bytes_done); }
    return { done, total };
  },
  eta() { const { done, total } = this.bytes(); return this.speed > 1024 ? Math.max(0, total - done) / this.speed : null; },
  moving() { return this.batch.some((i) => i.status === "uploading") || this.jobs.some((j) => j.status === "running") || this.incoming.some((a) => a.status === "receiving"); },
  summary() {
    const n = this.batch.length + this.liveJobs().length, fin = this.batch.filter((i) => !isLive(i)).length;
    if (!n && this.liveIn().length) return this.liveIn().map(inStatusText).join(" · ");
    if (this.active()) {
      const eta = this.eta(), mv = this.moving();
      return [mv ? fmtRate(this.speed) : "virus check", mv && eta != null ? fmtEta(eta) + " left" : null, `${fin} of ${n}`].filter(Boolean).join(" · ");
    }
    const c = countBy(this.batch);
    return [c.done && `${c.done} done`, c.landing && `${c.landing} in landing zone`, c.failed && `${c.failed} failed`].filter(Boolean).join(" · ") || "Nothing moving";
  },
};
function isLive(i) { return ["queued", "hashing", "uploading", "checking", "retrying"].includes(i.status); }
function countBy(list) {
  const c = { done: 0, landing: 0, failed: 0 };
  for (const i of list) if (i.status === "done") c.done++; else if (i.status === "failed") c.failed++; else if (i.status === "blocked" || i.status === "held") c.landing++;
  return c;
}
function fmtRate(b) { return b < 1 ? "—" : fmtSize(b) + "/s"; }
function fmtEta(s) {
  s = Math.max(1, Math.round(s));
  if (s < 60) return s + " s";
  if (s < 3600) return Math.floor(s / 60) + " min " + String(s % 60).padStart(2, "0") + " s";
  return Math.floor(s / 3600) + " h " + Math.round((s % 3600) / 60) + " min";
}
function fmtWhen(t) {
  const d = new Date(t * 1000), now = new Date();
  const day = d.toDateString() === now.toDateString() ? "today" : d.toDateString() === new Date(now.getTime() + 86400000).toDateString() ? "tomorrow" : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  return `${day} at ${d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`;
}
const OUTCOME_WORDS = { placed: "copied", replaced: "replaced", kept_both: "kept both", renamed: "renamed", identical: "already there", skipped: "skipped", blocked: "blocked by virus check", held: "held in landing zone" };
function xferStatusText(i) {
  switch (i.status) {
    case "queued": return "waiting";
    case "hashing": return "checking for duplicates…";
    case "uploading": return `${Math.floor((i.loaded / (i.size || 1)) * 100)}%`;
    case "retrying": return i.note || "connection lost, retrying…";
    case "paused": return `paused at ${Math.floor((i.loaded / (i.size || 1)) * 100)}%`;
    case "checking": return i.indeterminate ? i.note || "working…" : "virus check…";
    case "done": return i.outcome && i.outcome !== "placed" ? OUTCOME_WORDS[i.outcome] || i.outcome : i.indeterminate ? i.note || "done" : `${fmtSize(i.size)} · verified`;
    case "blocked": return "blocked: " + (i.note || "virus found");
    case "held": return i.note || "held for review";
    case "cancelled": return "cancelled";
    default: return "failed: " + (i.note || "error");
  }
}
const XFER_CLS = { queued: "queued", hashing: "checking", uploading: "", retrying: "held", paused: "queued", checking: "checking", done: "done", blocked: "blocked", held: "held", failed: "fail", cancelled: "queued" };

function xferAdd(item) {
  if (!xfer.batch.some(isLive)) { xfer.batch = []; xfer.samples = []; xfer.speed = 0; xfer.lastBytes = xfer.bytes().done; }
  item.id = ++xfer.seq; item.loaded = item.loaded || 0; item.t0 = Date.now();
  xfer.batch.push(item); xfer.items.unshift(item);
  if (xfer.items.length > 200) xfer.items.length = 200;
  xfer.dismissed = false;
  startTicker();
  return item;
}
function startTicker() { if (!xfer.timer) { xfer.lastT = performance.now(); xfer.lastBytes = xfer.bytes().done; xfer.timer = setInterval(xferTick, 500); } }
function xferSet(item, status, note) {
  item.status = status; if (note !== undefined) item.note = note;
  if (!isLive(item) && item.status !== "paused") item.t1 = Date.now();
  xferPaint();
}
function xferTick() {
  const now = performance.now(), { done } = xfer.bytes();
  const dt = (now - xfer.lastT) / 1000;
  if (dt > 0) {
    const inst = Math.max(0, done - xfer.lastBytes) / dt;
    xfer.speed = xfer.samples.length ? xfer.speed * 0.65 + inst * 0.35 : inst;
    if (xfer.moving()) { xfer.samples.push(xfer.speed); xfer.peak = Math.max(xfer.peak, xfer.speed); }
    if (xfer.samples.length > 40) xfer.samples.shift();
  }
  xfer.lastBytes = done; xfer.lastT = now;
  if (!xfer.active()) { clearInterval(xfer.timer); xfer.timer = null; xfer.speed = 0; }
  xferPaint();
}
function sparkPath(samples) {
  if (samples.length < 2) return "";
  const max = (Math.max(...samples) || 1) * 1.3, n = samples.length;
  const pts = samples.map((s, i) => `${((i / (n - 1)) * 100).toFixed(1)},${(27 - (s / max) * 24).toFixed(1)}`);
  return `M0,28 L${pts.join(" L")} L100,28 Z`;
}
function xferItemHtml(i) {
  const pct = i.indeterminate ? 0 : Math.min(100, (i.loaded / (i.size || 1)) * 100);
  const acts = i.status === "uploading" || i.status === "queued" || i.status === "retrying" ? `<button data-up-act="pause" data-up="${i.id}" title="Pause">Pause</button><button data-up-act="cancel" data-up="${i.id}" title="Cancel">Cancel</button>`
    : i.status === "paused" ? `<button data-up-act="resume" data-up="${i.id}">Resume</button><button data-up-act="cancel" data-up="${i.id}">Cancel</button>`
    : i.status === "failed" && i.file ? `<button data-up-act="resume" data-up="${i.id}">Retry</button>` : "";
  return `<li class="${XFER_CLS[i.status] || ""}"><span class="n">${esc(i.name)}</span><span class="s num">${esc(xferStatusText(i))}</span>
    ${arc(i.status === "done" || i.status === "blocked" || i.status === "failed" ? 1 : pct / 100, 24, "x-arc")}${acts ? `<span class="acts">${acts}</span>` : ""}</li>`;
}
// An arrival from another device. The phone sends one file after
// another; the hub counts them as one arrival until it goes quiet.
function inStatusText(a) {
  const n = a.files_done, tot = a.files_total;
  const count = tot ? `${n.toLocaleString()} of ${tot.toLocaleString()}` : `${n.toLocaleString()} file${n === 1 ? "" : "s"} so far`;
  const failed = a.files_failed ? ` · ${a.files_failed} didn't arrive` : "";
  switch (a.status) {
    case "receiving": return `${count}${a.rate ? " · " + fmtRate(a.rate) : ""}${failed}`;
    case "checking": return `${count} · virus check${failed}`;
    case "waiting": return `${count} · waiting for the next file${failed}`;
    default: return `${n.toLocaleString()} file${n === 1 ? "" : "s"} arrived · ${fmtSize(a.bytes_done)}${failed}`;
  }
}
function inPct(a) {
  if (a.status === "done") return 1;
  const cur = (a.current || []).reduce((s, c) => s + (c.size ? c.got / c.size : 0), 0);
  if (a.files_total) return Math.min(1, (a.files_done + (a.files_failed || 0) + cur) / a.files_total);
  return a.bytes_total ? Math.min(1, a.bytes_done / a.bytes_total) : 0;
}
function inItemHtml(a) {
  const cls = { receiving: "", checking: "checking", waiting: "queued", done: a.files_failed ? "held" : "done" }[a.status] || "";
  const phase = { receiving: "Inbound", checking: "Airlock", waiting: "Inbound", done: "Landed" }[a.status] || "";
  const c = (a.current || [])[0];
  const cur = c && a.status !== "done" ? `<span class="cur">${esc(c.name)}${c.phase === "checking" ? " · checking" : c.size ? ` · ${Math.floor(c.got / c.size * 100)}%` : ""}</span>` : "";
  const what = a.via === "browser" ? "Upload" : a.mine ? "From this phone's app" : "Backup";
  return `<li class="job incoming ${cls}"><span class="n"><span class="phase">${phase}</span>${esc(what)} from ${esc(a.from_name)} <span class="to">→ ${esc(a.to_label)}</span></span><span class="s num">${esc(inStatusText(a))}</span>
    ${arc(inPct(a), 24, "x-arc")}${cur}</li>`;
}
function jobStatusText(j) {
  const r = j.results || {};
  const res = Object.entries(r).filter(([, n]) => n).map(([k, n]) => `${n} ${k === "placed" && j.kind === "move" ? "moved" : OUTCOME_WORDS[k] || k}`).join(", ");
  switch (j.status) {
    case "scheduled": return `starts ${fmtWhen(j.run_at)}`;
    case "queued": return "waiting its turn";
    case "running": {
      const sp = xfer.jobSeen.get(j.id);
      const pct = j.bytes_total ? Math.floor((j.bytes_done / j.bytes_total) * 100) : 0;
      const eta = sp && sp.speed > 1024 ? ` · ${fmtEta(Math.max(0, j.bytes_total - j.bytes_done) / sp.speed)} left` : "";
      return `${pct}% · ${j.files_done}/${j.files_total} files${sp ? " · " + fmtRate(sp.speed) : ""}${eta}`;
    }
    case "paused": return `paused · ${j.files_done}/${j.files_total} files`;
    case "done": {
      const fr = Object.entries(j.freed || {}).filter(([, n]) => n);
      const freed = fr.length ? " · freed " + fr.map(([d, n]) => `${fmtSize(n)} on ${(devices().find((x) => x.id === d) || { name: "that computer" }).name}`).join(", ") + (j.to_trash ? " (in its Recycle Bin)" : "") : "";
      return (res || "done") + freed + (j.errors.length ? ` · ${j.errors.length} problem${j.errors.length === 1 ? "" : "s"}` : "");
    }
    case "failed": return "failed: " + (j.errors[0] || "error");
    default: return j.status;
  }
}
function jobItemHtml(j) {
  const pct = j.status === "done" ? 100 : j.bytes_total ? Math.min(100, (j.bytes_done / j.bytes_total) * 100) : 0;
  const cls = { scheduled: "queued sched", queued: "queued", running: j.current && j.current.startsWith("Virus") ? "checking" : "", paused: "queued", done: j.errors.length ? "held" : "done", failed: "fail", cancelled: "queued" }[j.status] || "";
  const a = (act, label) => `<button data-job-act="${act}" data-job="${esc(j.id)}">${label}</button>`;
  const acts = { scheduled: a("run", "Start now") + a("cancel", "Cancel"), queued: a("pause", "Pause") + a("cancel", "Cancel"),
    running: a("pause", "Pause") + a("cancel", "Cancel"), paused: a("resume", "Resume") + a("cancel", "Cancel"),
    failed: a("retry", "Retry") + a("remove", "Clear"), cancelled: a("retry", "Retry") + a("remove", "Clear"), done: a("remove", "Clear") }[j.status] || "";
  const cur = j.status === "running" && j.current ? `<span class="cur">${esc(j.current)}</span>` : "";
  const phase = { scheduled: "Countdown", queued: "On the pad", running: j.current && j.current.startsWith("Virus") ? "Airlock" : "In flight", paused: "Holding", done: j.errors.length ? "Landed · held" : "Landed", failed: "Aborted", cancelled: "Scrubbed" }[j.status] || "";
  // The green check: every file of a finished job matched its original's SHA-256 (all or nothing).
  const fp = j.verified ? `<span class="fp-ok" role="img" aria-label="Fingerprint checked" data-tip="Fingerprint checked: every file matches its original (SHA-256)">${ICONS.check}</span>` : "";
  return `<li class="job ${cls}"><span class="n">${phase ? `<span class="phase">${phase}</span>` : ""}${esc(j.label)} <span class="to">→ ${esc(j.to_label)}</span>${fp}</span><span class="s num">${esc(jobStatusText(j))}</span>
    ${arc(pct / 100, 24, "x-arc")}${cur}<span class="acts">${acts}</span></li>`;
}
let paintQueued = false;
function xferPaint() {
  if (paintQueued) return;
  paintQueued = true;
  requestAnimationFrame(() => { paintQueued = false; xferPaintNow(); });
}
// The page's CSP blocks inline style attributes, so widths are set from here.
function fillBars(root) { root.querySelectorAll("[data-pct]").forEach((i) => { i.style.width = i.dataset.pct + "%"; }); }
function xferPaintNow() {
  const dock = $("#dock"), live = xfer.active();
  const visibleJobs = xfer.jobs.filter((j) => j.status !== "done" && j.status !== "cancelled" || (Date.now() / 1000 - (j.finished || 0)) < 30);
  const n = xfer.batch.length + visibleJobs.length + xfer.incoming.length;
  const { done, total } = xfer.bytes();
  const p = total ? done / total : 0;
  dock.hidden = !n || xfer.dismissed || parseHash().page === "transfers";
  dock.classList.toggle("collapsed", xfer.collapsed);
  $("#dockToggle").setAttribute("aria-expanded", String(!xfer.collapsed));
  $("#dockRing").classList.toggle("done", !live);
  $("#dockRingArc").style.strokeDashoffset = (94.25 * (1 - (live ? p : 1))).toFixed(2);
  const sched = xfer.jobs.filter((j) => j.status === "scheduled").length;
  const up = xfer.batch.filter(isLive).length, jl = xfer.liveJobs().length, ins = xfer.liveIn();
  $("#dockTitle").textContent = live ? [up && `Uploading ${up}`, jl && `${jl} job${jl === 1 ? "" : "s"} running`, ins.length && `Receiving from ${[...new Set(ins.map((a) => a.from_name))].join(", ")}`].filter(Boolean).join(" · ")
    : sched ? `${sched} scheduled transfer${sched === 1 ? "" : "s"}` : "Transfers finished";
  $("#dockSub").textContent = live ? xfer.summary() : sched ? `Next ${fmtWhen(Math.min(...xfer.jobs.filter((j) => j.status === "scheduled").map((j) => j.run_at)))}` : xfer.summary();
  $("#dockSparkPath").setAttribute("d", sparkPath(xfer.samples));
  $("#dockList").innerHTML = xfer.incoming.map(inItemHtml).join("") + visibleJobs.map(jobItemHtml).join("") + xfer.batch.slice().reverse().sort((a, b) => (isLive(b) - isLive(a))).map(xferItemHtml).join("");
  fillBars($("#dockList"));
  const badge = $("#tabBadge");
  badge.hidden = !live; badge.textContent = live;
  const sideBadge = document.querySelector('#sideNav a[href="#/transfers"]');
  if (sideBadge) {
    let b = sideBadge.querySelector(".badge-n");
    if (live && !b) { b = document.createElement("b"); b.className = "badge-n live num"; sideBadge.appendChild(b); }
    if (b) { if (live) b.textContent = live; else b.remove(); }
  }
  if (parseHash().page === "transfers") paintTransfersPage();
  const allGood = !xfer.batch.some((i) => i.status !== "done") && !visibleJobs.some((j) => j.status !== "done" || j.errors.length)
    && !xfer.incoming.some((a) => a.status !== "done" || a.files_failed);
  if (!live && n && !sched && allGood && !xfer.hideTimer) {
    xfer.hideTimer = setTimeout(() => { xfer.hideTimer = null; if (!xfer.active()) { xfer.dismissed = true; xferPaint(); } }, 6000);
  }
}
$("#dockToggle").addEventListener("click", () => { xfer.collapsed = !xfer.collapsed; localSet("dockCollapsed", xfer.collapsed ? "1" : "0"); xferPaint(); });
$("#dockClose").addEventListener("click", () => { xfer.dismissed = true; xferPaint(); });
$("#dockHead").addEventListener("click", (e) => { if (!e.target.closest("button") && matchMedia("(max-width: 860px)").matches) location.hash = "#/transfers"; });

// Buttons on transfer rows (dock and Transfers page).
document.addEventListener("click", async (e) => {
  const jb = e.target.closest("[data-job-act]");
  if (jb) {
    e.stopPropagation();
    try { await postJSON("/api/jobs/action", { id: jb.dataset.job, action: jb.dataset.jobAct }); } catch (err) { toast(err.message); }
    return pollJobs();
  }
  const ub = e.target.closest("[data-up-act]");
  if (ub) {
    e.stopPropagation();
    const it = xfer.batch.find((i) => i.id === +ub.dataset.up) || xfer.items.find((i) => i.id === +ub.dataset.up);
    if (it) uploadAction(it, ub.dataset.upAct);
  }
});

// Jobs run on the hub, so this page only watches them: often while
// something is moving, rarely otherwise.
async function pollJobs() {
  clearTimeout(xfer.jobTimer);
  try {
    const r = await api("/api/jobs");
    const now = Date.now();
    for (const j of r.jobs) {
      const prev = xfer.jobSeen.get(j.id);
      if (j.status === "running") {
        if (prev && prev.status === "running" && now > prev.t) {
          const inst = Math.max(0, j.bytes_done - prev.bytes) / ((now - prev.t) / 1000);
          prev.speed = prev.speed ? prev.speed * 0.6 + inst * 0.4 : inst;
          prev.bytes = j.bytes_done; prev.t = now;
        } else xfer.jobSeen.set(j.id, { status: "running", bytes: j.bytes_done, t: now, speed: 0 });
      } else {
        if (prev && prev.status === "running" && (j.status === "done" || j.status === "failed")) onJobFinished(j);
        xfer.jobSeen.set(j.id, { status: j.status, bytes: j.bytes_done, t: now, speed: 0 });
      }
    }
    xfer.jobs = r.jobs;
    const wasIn = xfer.liveIn().length;
    xfer.incoming = r.incoming || [];
    for (const a of xfer.incoming) {
      const prev = xfer.inSeen.get(a.id);
      if (prev && prev !== "done" && a.status === "done") onArrivalFinished(a);
      xfer.inSeen.set(a.id, a.status);
    }
    if (xfer.liveIn().length && !wasIn) xfer.dismissed = false;
    if (xfer.liveJobs().length || xfer.liveIn().length) { if (xfer.liveJobs().length) xfer.dismissed = false; startTicker(); }
    if (state.sm && wasIn !== xfer.liveIn().length) refreshStarmap();
  } catch { /* offline for a moment */ }
  xferPaint();
  const busy = xfer.jobs.some((j) => j.status === "running" || j.status === "queued") || xfer.liveIn().length;
  xfer.jobTimer = setTimeout(pollJobs, busy ? 1000 : 15000);
}
function onArrivalFinished(a) {
  const n = a.files_done;
  if (!n && !a.files_failed) return;
  notifyWork("arrival");
  const where = { share: a.share, path: a.path };
  toast(`${n.toLocaleString()} file${n === 1 ? "" : "s"} arrived from ${a.from_name}`, 6000, { type: a.files_failed ? "error" : "success",
    desc: `${fmtSize(a.bytes_done)} in ${a.to_label}${a.files_failed ? `. ${a.files_failed} didn't arrive: the phone tries those again.` : ""}`,
    action: n ? { label: "Open", fn: () => go(where.share, where.path) } : null });
}
function onJobFinished(j) {
  if (!j.pipeline) notifyWork(j.errors.length ? "transfer_failed" : "transfer");  // a wormhole's copy says so itself
  const r = j.results || {};
  const parts = Object.entries(r).filter(([, n]) => n).map(([k, n]) => `${n} ${k === "placed" && j.kind === "move" ? "moved" : OUTCOME_WORDS[k] || k}`);
  const fr = Object.values(j.freed || {}).reduce((a, n) => a + n, 0);
  if (fr) parts.push(`${fmtSize(fr)} freed`);
  toast(j.label, 6000, { type: j.errors.length ? "error" : "success", desc: `${parts.join(", ") || "Done"}${j.errors.length ? `. ${j.errors.length} problem${j.errors.length === 1 ? "" : "s"}` : ""}`,
    action: j.errors.length ? { label: "See why", fn: () => { location.hash = "#/transfers"; } } : null });
  if (state.share && !parseHash().page) render();
}

function renderTransfersPage() {
  $("#main").innerHTML = `<div class="page">
    <div class="page-head"><div><h1>${TH("transfers")}</h1>${lede("Copies, moves and uploads, live.", "<p>Every file is checked piece by piece with SHA-256 on the way and saved under a hidden name until it's complete, so a file never shows up half-written. Uploads carry on from the last good piece if the Wi‑Fi drops. Copies and moves between computers run on the hub one at a time, can be scheduled, and go through the landing zone's virus check. On Wi‑Fi expect roughly 20–60 MB/s, on a cable about 110 MB/s.</p>")}</div></div>
    <div class="xfer-top">
    <div class="launch">
      <div class="launch-ring" id="xhRing"></div>
      <div class="launch-read">
        <p class="placard launch-phase" id="xhPhase">Standby</p>
        <dl class="launch-dl">
          <div><dt>Velocity</dt><dd class="num" id="xhSpeed">—</dd></div>
          <div><dt>T-minus</dt><dd class="num" id="xhEta">—</dd></div>
          <div><dt>Payload</dt><dd class="num" id="xhDone">—</dd></div>
        </dl>
      </div>
    </div>
    <div class="xfer-graph"><svg viewBox="0 0 100 28" preserveAspectRatio="none"><path id="xhSpark" d=""/></svg><small class="num" id="xhPeak"></small></div>
    </div>
    <div class="cols even">
      <div><section id="xhInSec" hidden><h2 class="section-title">Arriving from other devices</h2>
      <ul class="dock-list page-list" id="xhIn"></ul></section>
      <section><h2 class="section-title">Queue on the hub<button class="btn ghost small" id="clearDone">Clear finished</button></h2>
      <ul class="dock-list page-list" id="xhJobs"></ul></section></div>
      <section><h2 class="section-title">From this device</h2>
      <ul class="dock-list page-list" id="xhList"></ul></section>
    </div>
  </div>`;
  paintTransfersPage();
  pollJobs();
  $("#clearDone").addEventListener("click", async () => {
    for (const j of xfer.jobs.filter((x) => ["done", "failed", "cancelled"].includes(x.status))) {
      await postJSON("/api/jobs/action", { id: j.id, action: "remove" }).catch(() => {});
    }
    xfer.items = xfer.items.filter(isLive);
    pollJobs();
  });
}
function paintTransfersPage() {
  const sp = $("#xhSpeed"); if (!sp) return;
  const live = xfer.active(), eta = xfer.eta();
  sp.textContent = live ? fmtRate(xfer.speed) : "—";
  $("#xhEta").textContent = live && eta != null ? "T−" + fmtEta(eta) : live ? "checking" : "—";
  const fin = xfer.batch.filter((i) => !isLive(i)).length, n = xfer.batch.length + xfer.liveJobs().length + xfer.liveIn().length;
  $("#xhDone").textContent = n ? `${fin} / ${n}` : "—";
  // The launch readout. One ring for everything in flight.
  const { done, total } = xfer.bytes();
  const p = live ? (total ? done / total : 0) : n ? 1 : 0;
  const inFlight = xfer.batch.filter(isLive).length + xfer.liveJobs().length + xfer.liveIn().length;
  $("#xhRing").innerHTML = arc(p, 132, "launch-arc" + (live ? " live" : ""), live ? `${Math.floor(p * 100)}%` : n ? "Landed" : "Standby", 9);
  $("#xhPhase").textContent = live ? `In flight · ${inFlight} launch${inFlight === 1 ? "" : "es"}` : n ? "Landed · all done" : "Standby · nothing in flight";
  $("#xhSpark").setAttribute("d", sparkPath(xfer.samples));
  $("#xhPeak").textContent = xfer.peak ? "Peak this visit " + fmtRate(xfer.peak) : "";
  $("#xhJobs").innerHTML = xfer.jobs.length ? xfer.jobs.slice().reverse().map(jobItemHtml).join("") : `<li class="queued"><span class="n">No copy or move jobs. Right-click files (or long-press on a phone) and choose Copy to… or Move to….</span></li>`;
  $("#xhList").innerHTML = xfer.items.length ? xfer.items.map(xferItemHtml).join("") : `<li class="queued"><span class="n">Nothing uploaded from this device yet.</span></li>`;
  $("#xhInSec").hidden = !xfer.incoming.length;
  $("#xhIn").innerHTML = xfer.incoming.map(inItemHtml).join("");
  fillBars($("#xhJobs")); fillBars($("#xhList"));
}

/* ------------------------------------------------------------ copy, move and send (jobs) */

function destOf(share, path) { return share === "@inbox" ? { share: "@inbox", path: "" } : { share, path: path || "" }; }
function destLabel(dest) { return dest.to ? `${(state.devNames || {})[dest.to] || "another device"}'s Inbox` : joinPath(shareLabel(dest.share), dest.path).replace(/\//g, " › "); }

// Copy or move files and folders anywhere: between folders on the PC, from a
// linked computer to the PC, or to a read-write folder on a linked computer.
// Checks for duplicates first and asks what to do about them.
async function transfer(kind, entries, dest, opts = {}) {
  entries = entries.filter(Boolean);
  if (!entries.length) return;
  if (kind === "move" && entries.some((e) => !writable(e.share))) {
    toast("Those files are in a read-only folder, so they'll be copied instead.");
    kind = "copy";
  }
  if (!dest.to && !writable(dest.share)) return toast("That folder is read only. Make it read-write in the Stargate app on that computer.");
  if (kind === "move" && entries.every((e) => e.share === dest.share && e.rel.split("/").slice(0, -1).join("/") === (dest.path || ""))) return;
  if (!await cloudOk(dest)) return;
  const busy = toast("Checking for duplicates…", { type: "loading" });
  let check;
  try {
    check = await postJSON("/api/check", { dest, files: entries.map((e) => ({ name: e.name, size: e.size, dir: e.dir, src: { share: e.share, path: e.rel } })) });
  } catch (err) { busy.close(); return toast(err.message, { type: "error" }); }
  busy.close();
  const conflicts = check.files.map((r, i) => ({ ...r, entry: entries[i] })).filter((r) => r.exists || (r.same && r.same.length));
  let choice = { policies: {}, run_at: opts.run_at || null, skip: new Set() };
  if (conflicts.length) {
    choice = await askConflicts(conflicts, { verb: kind === "move" ? "Move" : "Copy", dest, schedule: true, run_at: opts.run_at });
    if (!choice) return;
  }
  const items = entries.filter((e) => !choice.skip.has(e.name));
  if (!items.length) return toast("Nothing to do: everything is already there.");
  try {
    const job = await postJSON("/api/jobs", {
      kind, dest, run_at: choice.run_at, policies: choice.policies,
      items: items.map((e) => ({ share: e.share, path: e.rel, dir: !!e.dir, size: e.size || 0 })),
    });
    toast(job.status === "scheduled" ? `${job.label} scheduled` : job.label, { type: "success", desc: job.status === "scheduled" ? `Runs ${fmtWhen(job.run_at)} on the hub` : `To ${job.to_label}`,
      action: { label: "View", fn: () => { location.hash = "#/transfers"; } } });
    exitSelect();
    xfer.dismissed = false;
    pollJobs();
  } catch (err) { toast(err.message); }
}

// The duplicate prompt: one row per clash, with a choice for each and a
// shortcut to apply one choice to all.
function askConflicts(conflicts, { verb, dest, schedule, run_at }) {
  return new Promise((resolve) => {
    const n = conflicts.length;
    const rows = conflicts.map((c, i) => {
      const e = c.entry || c;
      const same = c.same && c.same.length;
      const sameHere = same && c.exists && c.same.some((s) => s.path.split("/").pop() === c.exists.name);
      let what;
      if (sameHere) what = `<b class="ok">Same file is already there</b> (identical content)`;
      else if (c.exists && same) what = `A different file has this name. The same content is also at <b>${esc(c.same[0].where)}</b>`;
      else if (c.exists) what = c.exists.dir ? `A folder with this name is already there` : `A different file has this name (${fmtSize(c.exists.size)} there, ${fmtSize(e.size || 0)} here)`;
      else what = `Same content already at <b>${esc(c.same[0].where)}</b> under another name`;
      const def = sameHere || (!c.exists && same) ? "skip" : "keep_both";
      const opts = c.exists
        ? [["skip", "Skip"], ["replace", c.exists.dir ? "Merge" : "Replace"], ["keep_both", "Keep both"], ["rename", "Rename…"]]
        : [["skip", "Skip"], ["keep_both", verb === "Upload" ? "Upload anyway" : `${verb} anyway`]];
      return `<div class="clash" data-i="${i}"><div class="clash-name">${ICONS[e.dir ? "folder" : "file"]}<span><b>${esc(e.name)}</b><small>${what}</small></span></div>
        <select data-pol="${i}" aria-label="What to do with ${esc(e.name)}">${opts.map(([v, l]) => `<option value="${v}"${v === def ? " selected" : ""}>${l}</option>`).join("")}</select>
        <input class="rename-in" data-ren="${i}" value="${esc(e.name)}" hidden></div>`;
    }).join("");
    const body = openSheet(`${n} file${n === 1 ? "" : "s"} already ${n === 1 ? "exists" : "exist"} in ${destLabel(dest)}`, `
      <div class="apply-all"><span>For all:</span><button class="btn small" data-all="skip">Skip</button><button class="btn small" data-all="replace">Replace</button><button class="btn small" data-all="keep_both">Keep both</button></div>
      <div class="clashes">${rows}</div>
      ${schedule ? whenPicker(run_at) : ""}
      <p class="sheet-actions"><button class="btn ghost" data-cancel>Cancel</button><button class="btn primary" data-go-on>Continue</button></p>`);
    body.addEventListener("change", (e) => {
      const s = e.target.closest("[data-pol]");
      if (s) body.querySelector(`[data-ren="${s.dataset.pol}"]`).hidden = s.value !== "rename";
    });
    body.addEventListener("click", (e) => {
      const all = e.target.closest("[data-all]");
      if (all) body.querySelectorAll("[data-pol]").forEach((s) => {
        if ([...s.options].some((o) => o.value === all.dataset.all)) s.value = all.dataset.all;
        else if (all.dataset.all !== "skip") s.value = "keep_both";
        body.querySelector(`[data-ren="${s.dataset.pol}"]`).hidden = s.value !== "rename";
      });
      if (e.target.closest("[data-cancel]")) { closeSheet(); resolve(null); }
      if (e.target.closest("[data-go-on]")) {
        const out = { policies: {}, skip: new Set(), run_at: schedule ? readWhen(body) : null };
        if (schedule && out.run_at === false) return toast("Pick a time in the future.");
        conflicts.forEach((c, i) => {
          const e2 = c.entry || c;
          const v = body.querySelector(`[data-pol="${i}"]`).value;
          if (v === "skip") out.skip.add(e2.name);
          else out.policies[e2.name] = { policy: v, new_name: v === "rename" ? body.querySelector(`[data-ren="${i}"]`).value.trim() : null };
        });
        closeSheet(); resolve(out);
      }
    });
  });
}

// "When": now, tonight, or a time you pick. Jobs run on the hub, so the
// browser can be closed before they start.
function whenPicker(run_at) {
  const t = new Date(); t.setDate(t.getDate() + (t.getHours() >= 1 ? 1 : 0)); t.setHours(1, 0, 0, 0);
  const local = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  return `<div class="when"><span class="label-inline">When</span>
    <div class="seg small" data-when><button class="on" data-w="now">Now</button><button data-w="night" data-t="${Math.floor(t.getTime() / 1000)}">Tonight 1 AM</button><button data-w="pick">Pick a time</button></div>
    <input type="datetime-local" data-when-at value="${local(run_at ? new Date(run_at * 1000) : new Date(Date.now() + 3600000))}" hidden></div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-when] button");
  if (!b) return;
  const seg = b.parentElement;
  seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
  seg.parentElement.querySelector("[data-when-at]").hidden = b.dataset.w !== "pick";
});
function readWhen(root) {
  const b = root.querySelector("[data-when] button.on");
  if (!b || b.dataset.w === "now") return null;
  if (b.dataset.w === "night") return +b.dataset.t;
  const v = root.querySelector("[data-when-at]").value;
  const t = v ? new Date(v).getTime() / 1000 : 0;
  return t > Date.now() / 1000 + 30 ? t : false;
}

/* ------------------------------------------------------------ upload */

$("#uploadFab").addEventListener("click", () => $("#fileInput").click());
$("#uploadBtn").addEventListener("click", () => $("#fileInput").click());
$("#fileInput").addEventListener("change", (e) => { enqueue([...e.target.files]); e.target.value = ""; });
$("#fileInput").addEventListener("cancel", () => { sendTarget = null; });

function uploadTarget() {
  if (state.share && writable(state.share)) return destOf(state.share, state.path);
  if (state.info.upload_share) return { share: state.info.upload_share, path: "" };
  return null;
}

// The first time files go to a Google Drive folder, say so and ask. The hub
// refuses (428) until this folder has been confirmed once.
async function cloudOk(dest) {
  if (!dest || dest.to || !isRemote(dest.share)) return true;
  const d = deviceOf(dest.share);
  if (!d || d.kind !== "cloud") return true;
  const folder = folderName(dest.share);
  if ((d.cloud.acked || []).includes(folder)) return true;
  if (!await confirmDialog(`Send files to Google?`, `${d.name} › ${folder} is a Google Drive folder. Files you copy or upload here leave your home network and are stored by Google, with their names, dates and photo details. Stargate asks once for each Drive folder.`, "Send to Google Drive")) return false;
  try {
    await postJSON("/api/cloud/ack", { share: dest.share });
    d.cloud.acked = [...(d.cloud.acked || []), folder];
    const l = (state.info.links || []).find((x) => x.id === d.id);
    if (l && l.cloud) l.cloud.acked = d.cloud.acked;
    return true;
  } catch (err) { toast(err.message, { type: "error" }); return false; }
}

// ---- files shared to Stargate from another app (the share sheet)
// The service worker (sw.js) catches the share, keeps the files in its
// memory only (never on disk) and opens #/share; this page asks for them
// once and uploads them where the person chooses.
function sharedFromWorker() {
  return new Promise((ok) => {
    const sw = navigator.serviceWorker && navigator.serviceWorker.controller;
    if (!sw) return ok(null);
    const ch = new MessageChannel(), t = setTimeout(() => ok(null), 4000);
    ch.port1.onmessage = (e) => { clearTimeout(t); ok(e.data || null); };
    sw.postMessage({ type: "share-take" }, [ch.port2]);
  });
}
async function renderShareIn() {
  $("#main").innerHTML = `<div class="page-head"><div><h1>Shared to Stargate</h1><p>Getting what you shared…</p></div></div>`;
  const got = await sharedFromWorker();
  const files = (got && got.files) || [], text = got && [got.title, got.text, got.url].filter(Boolean).join("\n");
  if (!files.length && !text) {
    $("#main").innerHTML = emptyState(ICONS.upload, "Nothing arrived", "Share from the other app again. If it keeps happening, open Stargate first, then share.", `<a class="btn" href="#/">Home</a>`);
    return;
  }
  const up = state.info && state.info.upload_share;
  const here = uploadTarget() || (up ? { share: up, path: "" } : null);
  const total = files.reduce((a, f) => a + f.size, 0);
  $("#main").innerHTML = `<div class="page-head"><div><h1>Shared to Stargate</h1>${lede(files.length ? `${files.length} file${files.length === 1 ? "" : "s"}, ${fmtSize(total)}` : "Text")}</div></div>
    <section class="card comp-sec">
      ${files.length ? `<div class="rows">${files.slice(0, 50).map((f) => `<div class="row"><span class="thumb">${ICONS.doc}</span><span class="nm"><b>${esc(f.name)}</b><small class="where">${fmtSize(f.size)}</small></span></div>`).join("")}${files.length > 50 ? `<p class="muted pad">and ${files.length - 50} more</p>` : ""}</div>
        <div class="btn-row">${here && !isView() ? `<button class="btn primary" data-share-up>${ICONS.upload}Upload to ${esc(folderName(here.share) + (here.path ? " › " + here.path.split("/").pop() : ""))}</button>` : ""}
        <span class="muted">${isView() ? "This device can view and save files, but not add them." : "Or open any folder and paste (Ctrl+V), or drop them there."}</span></div>` : ""}
      ${text ? `<p class="muted">Text: <b>${esc(text.slice(0, 300))}</b></p>${isView() ? "" : `<div class="btn-row"><button class="btn${files.length ? "" : " primary"}" data-share-clip>${ICONS.paste}Put it on Portals</button></div>`}` : ""}
    </section>`;
  state.shared = files;
  const b = $("#main").querySelector("[data-share-up]");
  if (b) b.addEventListener("click", async () => { b.disabled = true; await enqueue(files, here); state.shared = null; if (here.share) go(here.share, here.path); });
  const c = $("#main").querySelector("[data-share-clip]");
  if (c) c.addEventListener("click", async () => {
    try { await postJSON("/api/clip/put", { text }); toast("On Portals", { type: "success", desc: "Your other devices can copy it from there." }); c.disabled = true; }
    catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
}

// Pick files → look for duplicates at the destination → ask → queue.
async function enqueue(files, dest) {
  if (!files.length) return;
  if (!dest) {
    dest = sendTarget ? { to: sendTarget } : uploadTarget();
    sendTarget = null;
  }
  if (!dest) return toast("Open a folder first, then upload.");
  if (!await cloudOk(dest)) return;
  let choice = { policies: {}, skip: new Set() }, busy = null;
  if (isDeposit(dest.share)) {
    // A remote Inbox never says what's in it, so there's nothing to compare
    // with: a name already there gets a number added on that computer.
  } else try {
    busy = toast("Checking for duplicates…", { type: "loading" });
    const chk = await postJSON("/api/check", { dest, files: files.map((f) => ({ name: f.name, size: f.size })) });
    const need = chk.files.map((r, i) => (r.need_hash ? i : -1)).filter((i) => i >= 0);
    if (need.length) {
      // Same size as something already there: fingerprint this copy to be sure.
      const hashes = [];
      for (const i of need) {
        busy.update(`Checking ${files[i].name} for duplicates…`);
        hashes.push({ name: files[i].name, size: files[i].size, sha256: await sha256File(files[i]) });
      }
      const hr = await postJSON("/api/check/hash", { dest, files: hashes });
      need.forEach((i, k) => { chk.files[i].same = hr.files[k].same; chk.files[i].sha256 = hashes[k].sha256; });
    }
    busy.close();
    const conflicts = chk.files.map((r, i) => ({ ...r, entry: files[i] })).filter((r) => r.exists || (r.same && r.same.length));
    if (conflicts.length) {
      choice = await askConflicts(conflicts, { verb: "Upload", dest, schedule: false });
      if (!choice) return;
    }
    files.forEach((f, i) => { f._sha = chk.files[i].sha256; });
  } catch (err) {
    if (busy) busy.close();
    if (/Please log in/.test(err.message)) return;
    toast("Couldn't check for duplicates (" + err.message + "). Uploading with Keep both.");
  }
  const toLabel = dest.to ? destLabel(dest) : folderName(dest.share) + (dest.path ? " › " + dest.path.split("/").pop() : "");
  let n = 0;
  for (const f of files) {
    if (choice.skip.has(f.name)) continue;
    const pol = choice.policies[f.name] || {};
    const it = xferAdd({ name: f.name, size: f.size, status: "queued", file: f, dest, policy: pol.policy || "keep_both", new_name: pol.new_name, sha: f._sha, toLabel });
    xfer.queue.push(it); n++;
  }
  if (!n) return toast("Nothing to upload: those files are already there.");
  if (matchMedia("(max-width: 860px)").matches) xfer.collapsed = true;
  pump();
}

function pump() {
  while (xfer.running < XFER_PARALLEL && xfer.queue.length) send(xfer.queue.shift());
  xferPaint();
}

function uploadAction(it, act) {
  if (act === "pause" && isLive(it)) {
    it.paused = true;
    if (it.xhr) it.xhr.abort();
    const qi = xfer.queue.indexOf(it);
    if (qi >= 0) xfer.queue.splice(qi, 1);
    xferSet(it, "paused");
  } else if (act === "resume" && (it.status === "paused" || it.status === "failed") && it.file) {
    it.paused = false; it.cancelled = false;
    if (!xfer.batch.includes(it)) xfer.batch.push(it);
    xferSet(it, "queued", "");
    xfer.queue.push(it); startTicker(); pump();
  } else if (act === "cancel") {
    it.cancelled = true;
    if (it.xhr) it.xhr.abort();
    const qi = xfer.queue.indexOf(it);
    if (qi >= 0) xfer.queue.splice(qi, 1);
    if (it.uid) postJSON("/api/up/cancel", { uid: it.uid }).catch(() => {});
    it.file = null;
    xferSet(it, "cancelled");
  }
}

// One file: start (or resume) an upload, then send checked pieces.
async function send(it) {
  xfer.running++;
  it.status = "uploading"; it.t0 = it.t0 || Date.now();
  const f = it.file, d = it.dest;
  const key = [f.name, f.size, f.lastModified, d.to || d.share, d.path || ""].join("|");
  try {
    const s = await postJSON("/api/up/start", { ...d, name: f.name, size: f.size, mtime: f.lastModified, key, policy: it.policy, new_name: it.new_name });
    if (s.warn && s.warn.length) limitWarn(s.warn[0]);
    it.uid = s.uid;
    let off = s.received, tries = 0;
    it.loaded = off;
    while (off < f.size) {
      if (it.paused || it.cancelled) throw new Error("stopped");
      const piece = new Uint8Array(await f.slice(off, Math.min(f.size, off + PIECE)).arrayBuffer());
      const sha = hex(await crypto.subtle.digest("SHA-256", piece));
      try {
        off = await putPiece(it, off, piece, sha);
        tries = 0;
        if (it.status !== "uploading") xferSet(it, "uploading", "");
      } catch (err) {
        if (it.paused || it.cancelled) throw err;
        if (err.status === 401) { showLogin(); throw err; }
        if (err.status && err.status < 500 && err.status !== 422 && err.status !== 408) throw err;
        tries++;
        if (tries > 12) throw new Error("the connection kept dropping");
        const wait = Math.min(30, 2 ** Math.min(tries, 5));
        xferSet(it, "retrying", err.status === 422 ? "piece arrived damaged, resending…" : `connection lost, retrying in ${wait} s…`);
        await new Promise((r) => setTimeout(r, wait * 1000));
        // Ask the hub how far it got, in case the piece arrived after all.
        const again = await postJSON("/api/up/start", { ...d, name: f.name, size: f.size, mtime: f.lastModified, key, policy: it.policy, new_name: it.new_name }).catch(() => null);
        if (again) { it.uid = again.uid; off = again.received; }
        it.loaded = off;
      }
    }
    it.loaded = f.size;
    xferSet(it, "checking");
    const r = await postJSON("/api/up/finish", { uid: it.uid, sha256: it.sha || undefined });
    finish(it, r.status || "delivered", r.detail, r.outcome);
  } catch (err) {
    if (it.paused || it.cancelled) { xfer.running--; pump(); return; }
    finish(it, "failed", err.message);
  }
}
function putPiece(it, off, piece, sha) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    it.xhr = xhr;
    xhr.open("PUT", "/api/up/chunk");
    xhr.setRequestHeader("X-Stargate", "1");
    xhr.setRequestHeader("X-Upload", it.uid);
    xhr.setRequestHeader("X-Offset", String(off));
    xhr.setRequestHeader("X-Chunk-SHA256", sha);
    xhr.upload.onprogress = (e) => { it.loaded = off + e.loaded; xferPaint(); };
    xhr.onload = () => {
      it.xhr = null;
      let r = {};
      try { r = JSON.parse(xhr.responseText); } catch {}
      if (xhr.status === 200) return resolve(r.received);
      const e = new Error(r.error || xhr.statusText || "failed"); e.status = xhr.status; reject(e);
    };
    xhr.onerror = xhr.ontimeout = () => { it.xhr = null; const e = new Error("connection lost"); e.status = 0; reject(e); };
    xhr.onabort = () => { it.xhr = null; reject(new Error("stopped")); };
    xhr.send(piece);
  });
}
function hex(buf) { return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join(""); }

// status comes from the landing zone: delivered (scanned clean), blocked
// (the virus scanner flagged it), held (couldn't be scanned), or still
// waiting/scanning when the hub stopped waiting.
function finish(it, status, msg, outcome) {
  xfer.running--;
  if (status === "delivered") { it.outcome = outcome; it.file = null; xferSet(it, "done"); }
  else if (status === "blocked") { it.file = null; xferSet(it, "blocked", msg || "virus found"); }
  else if (status === "failed") xferSet(it, "failed", msg);
  else if (status === "quarantined") { it.file = null; xferSet(it, "blocked", "quarantined: the virus check flagged it or couldn't check it"); }
  else if (status === "interrupted") { it.file = null; xferSet(it, "failed", "interrupted: the remote computer went offline before it confirmed this file. Send it again when it's back."); }
  else { it.file = null; xferSet(it, "held", status === "error" ? "held: " + (msg || "couldn't check") : status === "held" ? "held for review" : "still being checked"); }
  if (!xfer.running && !xfer.queue.length) {
    const c = countBy(xfer.batch);
    notifyWork(c.failed || c.landing ? "uploads_failed" : "uploads");
    if (it.dest.share === state.share && (it.dest.path || "") === state.path) render();
    if (c.landing) toast(`${c.landing} file${c.landing === 1 ? "" : "s"} waiting in the landing zone.`);
    else if (!c.failed && it.dest.to) toast("Sent. It's in that device's Inbox.");
  }
  pump();
}

window.addEventListener("beforeunload", (e) => { if (xfer.running || xfer.queue.length) { e.preventDefault(); e.returnValue = ""; } });

// SHA-256 of a whole file, read in pieces (Web Crypto can't hash a stream),
// used only when a same-size file already exists at the destination.
async function sha256File(file) {
  const h = sha256Init();
  for (let off = 0; off < file.size; off += PIECE) {
    sha256Update(h, new Uint8Array(await file.slice(off, off + PIECE).arrayBuffer()));
  }
  return sha256Final(h);
}
const K256 = new Uint32Array([0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2]);
function sha256Init() { return { h: new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]), buf: new Uint8Array(64), n: 0, len: 0, w: new Uint32Array(64) }; }
function sha256Block(s, d, o) {
  const w = s.w, H = s.h;
  for (let i = 0; i < 16; i++) w[i] = (d[o + 4 * i] << 24) | (d[o + 4 * i + 1] << 16) | (d[o + 4 * i + 2] << 8) | d[o + 4 * i + 3];
  for (let i = 16; i < 64; i++) {
    const a = w[i - 15], b = w[i - 2];
    const s0 = ((a >>> 7) | (a << 25)) ^ ((a >>> 18) | (a << 14)) ^ (a >>> 3);
    const s1 = ((b >>> 17) | (b << 15)) ^ ((b >>> 19) | (b << 13)) ^ (b >>> 10);
    w[i] = (w[i - 16] + s0 + w[i - 7] + s1) | 0;
  }
  let a = H[0], b = H[1], c = H[2], dd = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
  for (let i = 0; i < 64; i++) {
    const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
    const t1 = (h + S1 + ((e & f) ^ (~e & g)) + K256[i] + w[i]) | 0;
    const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
    const t2 = (S0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
    h = g; g = f; f = e; e = (dd + t1) | 0; dd = c; c = b; b = a; a = (t1 + t2) | 0;
  }
  H[0] += a; H[1] += b; H[2] += c; H[3] += dd; H[4] += e; H[5] += f; H[6] += g; H[7] += h;
}
function sha256Update(s, data) {
  let i = 0;
  s.len += data.length;
  if (s.n) {
    while (s.n < 64 && i < data.length) s.buf[s.n++] = data[i++];
    if (s.n < 64) return;
    sha256Block(s, s.buf, 0); s.n = 0;
  }
  for (; i + 64 <= data.length; i += 64) sha256Block(s, data, i);
  while (i < data.length) s.buf[s.n++] = data[i++];
}
function sha256Final(s) {
  const bits = s.len * 8;
  const pad = new Uint8Array(((s.n < 56 ? 56 : 120) - s.n) + 8);
  pad[0] = 0x80;
  const hi = Math.floor(bits / 2 ** 32), lo = bits >>> 0, L = pad.length;
  pad[L - 8] = hi >>> 24; pad[L - 7] = hi >>> 16; pad[L - 6] = hi >>> 8; pad[L - 5] = hi;
  pad[L - 4] = lo >>> 24; pad[L - 3] = lo >>> 16; pad[L - 2] = lo >>> 8; pad[L - 1] = lo;
  const len = s.len; sha256Update(s, pad); s.len = len;
  return [...s.h].map((x) => (x >>> 0).toString(16).padStart(8, "0")).join("");
}

/* ------------------------------------------------------------ file manager: right-click, drag and drop, keys */

// Read only: you can view, save and copy files from it. Read-write: files can
// also be added, renamed, moved and deleted there. Everything on the hub is
// read-write; a linked computer chooses per folder in the Stargate app.
function isView() { return ((state.info && state.info.role) || (state.me && state.me.role)) === "view"; }
function writable(share) {
  if (isView()) return false;  // the hub refuses changes from a View-only device anyway
  if (!share || share === "@inbox") return true;
  if (share === state.share && state.hereRO && !parseHash().page) return false;
  if (!isRemote(share)) {
    const s = ((state.info && state.info.shares) || []).find((x) => x.name === share);
    return !(s && s.readonly);
  }
  const [, id, ...rest] = share.split(":");
  const l = ((state.info && state.info.links) || []).find((x) => x.id === id);
  return !!(l && l.online && (l.writable || []).includes(rest.join(":")));
}
function accessOf(dev) {
  if (dev.kind === "hub" && !state.info.away) return "Read-write";
  const n = dev.shares.filter((s) => writable(s.id)).length;
  return n === 0 ? "Read only" : n === dev.shares.length ? "Read-write" : `${n} of ${dev.shares.length} read-write`;
}

function itemEl(el) { return el && el.closest("[data-key]"); }
function allItemEls() { return [...$("#main").querySelectorAll("[data-key]")]; }

// Ctrl/⌘-click adds to the selection, Shift-click selects a range, like a
// desktop file manager. A plain click still opens.
let lastClicked = null;
function selectWithMods(el, e) {
  const key = el.dataset.key;
  // As in Explorer, the file already clicked is part of a Ctrl/Shift-click selection
  if (!state.selecting) { startSelect(); if (state.cur && state.cur !== key && shown(state.cur)) { state.selected.add(state.cur); lastClicked = lastClicked || state.cur; paintMarks(); } }
  if (e.shiftKey && lastClicked) {
    const keys = orderedKeys(), a = keys.indexOf(lastClicked), b = keys.indexOf(key);
    if (a >= 0 && b >= 0) {
      for (const k of keys.slice(Math.min(a, b), Math.max(a, b) + 1)) state.selected.add(k);
      paintMarks();
      updateSel();
      return;
    }
  }
  toggleSel(el, key);
  lastClicked = key;
}
function startSelect() {
  state.selecting = true;
  $("#main").classList.add("selecting");
  $("#selectBar").hidden = false; $("#uploadFab").hidden = true;
  updateSel();
}
function selectOnly(el) {
  state.selected.clear();
  allItemEls().forEach((x) => x.classList.remove("sel"));
  startSelect();
  toggleSel(el, el.dataset.key);
  lastClicked = el.dataset.key;
}
function selectAll() {
  startSelect();
  orderedKeys().forEach((k) => state.selected.add(k));
  paintMarks();
  updateSel();
}
// With a modifier key, items join the selection instead.
document.addEventListener("click", (e) => {
  const el = e.target.closest("#main [data-key]");
  if (!el) return;
  if (e.ctrlKey || e.metaKey || e.shiftKey) {
    e.preventDefault(); e.stopImmediatePropagation();
    selectWithMods(el, e);
  }
}, true);

// ---- context menu
function openCtx(x, y, html) {
  const m = $("#ctx");
  m.innerHTML = html;
  m.hidden = false;
  const phone = matchMedia("(max-width: 860px)").matches;
  m.classList.toggle("as-sheet", phone);
  if (!phone) {
    const r = m.getBoundingClientRect();
    m.style.left = Math.min(x, innerWidth - r.width - 8) + "px";
    m.style.top = Math.min(y, innerHeight - r.height - 8) + "px";
  } else { m.style.left = ""; m.style.top = ""; }
  const first = m.querySelector("button:not([disabled])");
  if (first) first.focus({ preventScroll: true });
}
function closeCtx() { $("#ctx").hidden = true; }
const CTX_ICON = { open: "open", save: "save", share: "share", "copy-to": "copyTo", "move-to": "moveTo", send: "send", "clip-copy": "copyTo", "clip-cut": "cut", paste: "paste",
  rename: "pencil", info: "info", delete: "trash", upload: "upload", mkdir: "folderPlus", "select-all": "checkSq", view: "grid", refresh: "refresh", "show-folder": "folder",
  zip: "archive", "zip-here": "archive", newtext: "file", edit: "pencil", fav: "star", "album-add": "album", guest: "guest", "guest-here": "guest", "guest-once": "link", proton: "cloud",
  access: "lock", "access-here": "lock", "wm-add": "flow", "wm-add-here": "flow", "open-tab": "plus", "pc-share": "share", "pc-share-here": "share", pin: "pin", "pin-here": "pin" };
function ctxBtn(act, label, opts = {}) {
  const key = opts.key ? opts.key.replace("Ctrl+", MOD.trim() === "⌘" ? "⌘" : "Ctrl+") : "";
  return `<button role="menuitem" data-ctx="${act}"${opts.disabled ? " disabled" : ""}${opts.danger ? ' class="danger"' : ""}>${ICONS[CTX_ICON[act]] || ""}<span class="lbl">${label}</span>${key ? `<kbd>${key}</kbd>` : ""}</button>`;
}
function itemMenu(entries) {
  const one = entries.length === 1 ? entries[0] : null;
  const files = entries.filter((e) => !e.dir);
  const canWrite = entries.every((e) => writable(e.share));
  const n = entries.length;
  const head = one ? esc(one.name) : `${n} items`;
  const pg = parseHash().page, inSearch = ["search", "favourites", "album"].includes(pg);
  return `<div class="ctx-head">${head}</div>
    ${one ? ctxBtn("open", "Open", { key: "Enter" }) : ""}
    ${one && one.dir ? ctxBtn("open-tab", "Open in new tab", { key: "Ctrl+click" }) : ""}
    ${one && !one.dir && isEditable(one) && canWrite && !isView() ? ctxBtn("edit", "Edit") : ""}
    ${one && inSearch ? ctxBtn("show-folder", "Show in folder") : ""}
    ${files.length ? ctxBtn("save", files.length > 1 ? `Save ${files.length} files` : "Save to this device") : ""}
    ${files.length ? ctxBtn("share", "Share…") : ""}
    ${ctxBtn("zip", n > 1 || (one && one.dir) ? "Save as ZIP" : "Save as ZIP")}
    ${!isView() && files.length ? ctxBtn("fav", files.every(isFav) ? "Remove from Favourites" : "Add to Favourites") : ""}
    ${!isView() && files.length ? ctxBtn("album-add", "Add to album…") : ""}
    ${!isView() && one && one.dir ? ctxBtn("guest", "Share with a guest…") : ""}
    ${!isView() && one && one.share !== "@inbox" && !String(one.share).startsWith("@") ? ctxBtn("guest-once", "One-time link…") : ""}
    ${protonOffered(one) ? ctxBtn("proton", "Share via Proton Drive…") : ""}
    ${!isView() && one && one.dir && accessable(one.share) ? ctxBtn("access", "Who can see this…") : ""}
    ${one && one.dir && one.share === "@pc" && state.info && state.info.here ? ctxBtn("pc-share", "Share this folder…") : ""}
    ${!isView() && one && one.dir ? ctxBtn("pin", isPinned(one.share, one.rel) ? "Unpin from the sidebar" : "Pin to the sidebar") : ""}
    ${!isView() && one && one.dir && wmPlace(one.share) ? ctxBtn("wm-add", "Add to the wormhole map") : ""}
    <hr>
    ${ctxBtn("copy-to", "Copy to…")}
    ${ctxBtn("move-to", "Move to…", { disabled: !canWrite })}
    ${files.length ? ctxBtn("send", "Send to a device…") : ""}
    ${ctxBtn("clip-copy", "Copy", { key: "Ctrl+C" })}
    ${ctxBtn("clip-cut", "Cut", { key: "Ctrl+X", disabled: !canWrite })}
    <hr>
    ${one ? ctxBtn("rename", "Rename", { key: "F2", disabled: !canWrite }) : ""}
    ${one && !one.dir ? ctxBtn("info", "Info") : ""}
    ${pg === "album" && !isView() ? ctxBtn("album-remove", "Remove from this album") : ""}
    ${ctxBtn("delete", "Delete", { key: "Del", danger: true, disabled: !canWrite })}
    ${!canWrite ? `<div class="ctx-note">${ICONS.lock} Read-only folder</div>` : ""}`;
}
function folderMenu() {
  const w = writable(state.share);
  return `<div class="ctx-head">${esc(folderName(state.share))}${state.path ? " › " + esc(state.path.split("/").pop()) : ""}</div>
    ${ctxBtn("upload", "Upload files here…", { disabled: !w })}
    ${ctxBtn("mkdir", "New folder", { disabled: !w })}
    ${isRemote(state.share) ? "" : ctxBtn("newtext", "New text file", { disabled: !w })}
    ${ctxBtn("paste", state.clip ? `Paste ${state.clip.entries.length} item${state.clip.entries.length === 1 ? "" : "s"}` : "Paste", { key: "Ctrl+V", disabled: !state.clip || !w })}
    <hr>
    ${ctxBtn("zip-here", "Save this folder as ZIP")}
    ${!isView() && state.share !== "@inbox" ? ctxBtn("guest-here", "Share this folder with a guest…") : ""}
    ${!isView() && accessable(state.share) ? ctxBtn("access-here", "Who can see this folder…") : ""}
    ${state.share === "@pc" && state.path && state.info && state.info.here ? ctxBtn("pc-share-here", "Share this folder…") : ""}
    ${!isView() ? ctxBtn("pin-here", isPinned(state.share, state.path) ? "Unpin from the sidebar" : "Pin to the sidebar") : ""}
    ${!isView() && wmPlace(state.share) ? ctxBtn("wm-add-here", "Add this folder to the wormhole map") : ""}
    <hr>
    ${ctxBtn("select-all", "Select all", { key: "Ctrl+A" })}
    ${ctxBtn("view", state.view === "grid" ? "Show as list" : "Show as grid").replace(ICONS.grid, state.view === "grid" ? ICONS.list : ICONS.grid)}
    ${ctxBtn("refresh", "Refresh")}
    ${!w ? `<div class="ctx-note">${ICONS.lock} Read only: change this in the Stargate app on that computer</div>` : ""}`;
}
function ctxTargets(el) {
  // The menu acts on the selection if you right-clicked inside it, else on
  // just that item (without switching to select mode).
  state.ctxEntries = el && !state.selected.has(el.dataset.key) ? [shown(el.dataset.key)].filter(Boolean) : selectedEntries();
  return state.ctxEntries;
}
document.addEventListener("contextmenu", (e) => {
  if (!state.info || !$("#viewer").hidden || anyModal()) return;
  const el = e.target.closest("#main") ? itemEl(e.target) : null;
  // right-click anywhere in a folder's empty space (not only right
  // under the files) gives the folder's menu.
  if (!el && (!state.share || parseHash().page || !(e.target.closest("#main") || isFreeSpace(e.target)))) return;
  if (!el && e.target.closest("input, textarea, [contenteditable]")) return;
  e.preventDefault();
  if (!el && state.selecting) { exitSelect(); allItemEls().forEach((x) => x.classList.remove("sel")); }
  if (el && state.cur !== el.dataset.key && !state.selected.has(el.dataset.key)) setCur(el.dataset.key);
  openCtx(e.clientX, e.clientY, el ? itemMenu(ctxTargets(el)) : folderMenu());
});
// Long-press on a phone opens the same menu.
(() => {
  let timer = null, sx = 0, sy = 0;
  $("#main").addEventListener("touchstart", (e) => {
    const el = itemEl(e.target);
    if (!el || e.touches.length > 1) return;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY;
    timer = setTimeout(() => {
      timer = null;
      if (navigator.vibrate) navigator.vibrate(12);
      el.dataset.longpress = "1";
      openCtx(sx, sy, itemMenu(ctxTargets(el)));
    }, 520);
  }, { passive: true });
  const cancel = (e) => {
    if (!timer) return;
    if (e.type === "touchmove" && Math.hypot(e.touches[0].clientX - sx, e.touches[0].clientY - sy) < 10) return;
    clearTimeout(timer); timer = null;
  };
  $("#main").addEventListener("touchmove", cancel, { passive: true });
  $("#main").addEventListener("touchend", cancel, { passive: true });
  // The click after a long press shouldn't also open the item.
  $("#main").addEventListener("click", (e) => {
    const el = itemEl(e.target);
    if (el && el.dataset.longpress) { delete el.dataset.longpress; e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
})();
document.addEventListener("click", (e) => { if (!e.target.closest("#ctx")) closeCtx(); });
window.addEventListener("blur", closeCtx);
window.addEventListener("scroll", closeCtx, { passive: true });

$("#ctx").addEventListener("click", (e) => {
  const b = e.target.closest("[data-ctx]");
  if (!b || b.disabled) return;
  closeCtx();
  const ents = state.ctxEntries && state.ctxEntries.length ? state.ctxEntries : selectedEntries();
  state.ctxEntries = null;
  runAction(b.dataset.ctx, ents);
});

async function runAction(act, entries) {
  const one = entries[0];
  switch (act) {
    case "open":
      if (one.dir) return go(one.share, one.rel);
      if (one.band && SBAND.list.includes(one)) { exitSelect(); return openViewer(SBAND.list.indexOf(one), SBAND.list); }
      if (one.kind === "image" || one.kind === "video") {
        const i = state.media.indexOf(one);
        if (i >= 0) { exitSelect(); return openViewer(i); }
      }
      exitSelect();
      return openFile(one, [...state.shown.values()]);
    case "save": return entries.filter((f) => !f.dir).forEach((f, i) => setTimeout(() => downloadFile(f), i * 400));
    case "share": return shareFiles(entries.filter((f) => !f.dir));
    case "copy-to": return pickFolder(`Copy ${countLabel(entries)} to…`, (to, when) => transfer("copy", entries, to, { run_at: when }), "Copy here", { schedule: true });
    case "move-to": return pickFolder(`Move ${countLabel(entries)} to…`, (to, when) => transfer("move", entries, to, { run_at: when }), "Move here", { schedule: true });
    case "send": return sendToDevice(entries);
    case "clip-copy": case "clip-cut":
      state.clip = { kind: act === "clip-cut" ? "move" : "copy", entries };
      return toast(`${countLabel(entries)} ${act === "clip-cut" ? "cut" : "copied"}. Open a folder and press Ctrl+V (or right-click › Paste).`);
    case "paste":
      if (!state.clip || !state.share) return;
      transfer(state.clip.kind, state.clip.entries, destOf(state.share, state.path));
      if (state.clip.kind === "move") state.clip = null;
      return;
    case "show-folder": return showInFolder(one);
    case "rename": return renameEntry(one);
    case "info": return showInfo(one);
    case "delete": return deleteEntries(entries);
    case "upload": return $("#fileInput").click();
    case "mkdir": return newFolder();
    case "newtext": return newTextFile();
    case "edit": return openEditor(one);
    case "select-all": return selectAll();
    case "view": state.view = state.view === "grid" ? "list" : "grid"; localSet("view", state.view); return renderFolder();
    case "refresh": return render();
    case "album-remove": return albumRemove(entries);
    case "zip": return saveZip(entries);
    case "zip-here": return saveZip([{ share: state.share, rel: state.path, name: folderName(state.share), dir: true }]);
    case "fav": { const on = !entries.filter((f) => !f.dir).every(isFav); return setFav(entries.filter((f) => !f.dir), on); }
    case "album-add": return addToAlbum(entries.filter((f) => !f.dir));
    case "guest": return guestDialog({ share: one.share, path: one.rel, name: one.name });
    case "guest-once": return guestDialog({ share: one.share, path: one.rel, name: one.name, file: !one.dir }, true);
    case "proton": return protonDialog({ share: one.share, path: one.rel, name: one.name, file: !one.dir });
    case "guest-here": return guestDialog({ share: state.share, path: state.path, name: state.path ? state.path.split("/").pop() : folderName(state.share) });
    case "access": return openFolderAccess(one.share, one.rel);
    case "open-tab": return newTab(one.share, one.rel, { background: true });
    case "access-here": return openFolderAccess(state.share, state.path);
    case "pc-share": return shareFromPC(one.rel);
    case "pc-share-here": return shareFromPC(state.path);
    case "pin": return togglePin(one.share, one.rel);
    case "pin-here": return togglePin(state.share, state.path);
    case "wm-add": return wmAdd(one.share, one.rel);
    case "wm-add-here": return wmAdd(state.share, state.path);
  }
}
function countLabel(entries) { return entries.length === 1 ? `“${entries[0].name}”` : `${entries.length} items`; }
async function renameEntry(f) {
  if (!f || !writable(f.share)) return toast("That folder is read only.", { type: "error" });
  const dot = f.dir ? -1 : f.name.lastIndexOf(".");
  const name = await promptDialog(`Rename ${f.dir ? "folder" : "file"}`, f.name, "Rename", "", dot > 0 ? dot : null);
  if (!name || name === f.name) return;
  const parent = f.rel.split("/").slice(0, -1).join("/");
  try {
    await postJSON("/api/rename", { share: f.share, path: f.rel, name });
    exitSelect(); refreshView();
    toast(`Renamed to “${name}”`, { type: "success", action: { label: "Undo", fn: async () => {
      try { await postJSON("/api/rename", { share: f.share, path: joinPath(parent, name), name: f.name }); refreshView(); toast("Rename undone", 2000); }
      catch (err) { toast(err.message, { type: "error" }); }
    } } });
  } catch (err) { toast(err.message, { type: "error" }); }
}
// Delete waits a few seconds before it really happens, so Undo is instant
// and nothing has to be restored. If the page closes meanwhile, the delete is
// sent on the way out.
const pendingDeletes = new Set();
async function deleteEntries(items) {
  if (!items.length) return;
  if (items.some((f) => !writable(f.share))) return toast("Some of those are in a read-only folder.", { type: "error" });
  const remote = items.some((f) => isRemote(f.share));
  const bin = true;  // every delete goes to the Trash first, on every computer
  if (items.length > 20 && !await confirmDialog(`Delete ${items.length} items?`, "They go to the Trash, where you can put them back for 30 days.", "Delete", true)) return;
  const body = { items: items.map((f) => ({ share: f.share, path: f.rel })) };
  exitSelect();
  const keys = new Set(items.map((f) => f.key));
  const inFolder = state.share && !parseHash().page;
  // The keyboard carries on from the next item, not from nowhere.
  const order = orderedKeys(), hadFocus = document.activeElement && document.activeElement.closest && document.activeElement.closest("#main [data-key]");
  const last = Math.max(...items.map((f) => order.indexOf(f.key)));
  const next = order.slice(last + 1).find((k) => !keys.has(k)) || order.slice(0, last).reverse().find((k) => !keys.has(k));
  const hide = () => {
    if (inFolder) {
      state.entries = state.entries.filter((e) => !keys.has(e.key));
      if (keys.has(state.cur)) state.cur = null;
      renderFolder();
      if (next && (hadFocus || state.cur === null)) setCur(next, { scroll: !!hadFocus, focus: !!hadFocus });
    }
    else allItemEls().forEach((el) => { if (keys.has(el.dataset.key)) el.classList.add("gone"); });
  };
  hide();
  const job = { body, done: false };
  const run = async () => {
    if (job.done) return; job.done = true; pendingDeletes.delete(job);
    try { await postJSON("/api/delete", body); refreshView(); }
    catch (err) { toast(err.message, { type: "error" }); refreshView(); }
  };
  pendingDeletes.add(job);
  const t = toast(`${items.length === 1 ? `“${items[0].name}”` : items.length + " items"} ${bin ? "moved to the Trash" : "deleted"}`, 6000, {
    type: "success", desc: bin ? `Kept ${state.info.trash_days || 30} days under Trash in the sidebar, then it goes to ${remote ? (deviceOf(items[0].share) || {}).name + "'s" : "the PC's"} Recycle Bin` : "",
    action: bin ? { label: "Undo", fn: () => { job.done = true; pendingDeletes.delete(job); clearTimeout(job.timer); refreshView(); toast("Delete undone", 2000); } } : null,
  });
  job.timer = setTimeout(run, bin ? 6000 : 0);
  t.el.addEventListener("mouseenter", () => clearTimeout(job.timer));
  t.el.addEventListener("mouseleave", () => { if (!job.done) job.timer = setTimeout(run, 2500); });
}
window.addEventListener("pagehide", () => {
  for (const job of pendingDeletes) {
    job.done = true;
    fetch("/api/delete", { method: "POST", keepalive: true, credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Stargate": "1" }, body: JSON.stringify(job.body) });
  }
});

// ---- keyboard
document.addEventListener("keydown", (e) => {
  if (!state.info || anyModal()) return;
  if (e.target.closest("input, textarea, select, [contenteditable]")) return;
  const mod = e.ctrlKey || e.metaKey;
  const sel = selectedEntries();
  if (e.key === "Escape") { closeCtx(); if (state.selecting) { exitSelect(); allItemEls().forEach((x) => x.classList.remove("sel")); } else if (state.cur) setCur(null); return; }
  const pg = parseHash().page;
  const cur = !state.selecting && state.cur ? shown(state.cur) : null;
  // A focused button or link keeps its own Enter: only the item itself, or nothing in particular, opens the current item.
  const onControl = e.target.closest && e.target.closest("button, a, [role='menuitem'], summary") && !e.target.closest("#main [data-key]");
  if (cur && !pg && !mod && state.share && !onControl) {
    if (e.key === "Enter") { e.preventDefault(); return openEntry(cur); }
    if (e.key === "F2") { e.preventDefault(); return renameEntry(cur); }
    if (e.key === "Delete") { e.preventDefault(); return deleteEntries([cur]); }
  }
  if (!pg && state.share && !mod && ["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(e.key) && !state.selecting) {
    if (VW) {
      const keys = VW.order;
      if (!keys.length) return;
      e.preventDefault();
      let i = keys.indexOf(state.cur);
      if (i < 0) i = e.key === "ArrowUp" || e.key === "ArrowLeft" ? keys.length : -1;
      const at = VW.pos.get(keys[Math.max(0, Math.min(keys.length - 1, i))]);
      const per = (e.key === "ArrowDown" || e.key === "ArrowUp") && at ? VW.secs[at[0]].cols : 1;
      const step = (e.key === "ArrowDown" || e.key === "ArrowRight") ? per : -per;
      return setCur(keys[Math.max(0, Math.min(keys.length - 1, i + step))], { scroll: true, focus: true });
    }
    const els = allItemEls();
    if (!els.length) return;
    e.preventDefault();
    let i = els.findIndex((x) => x.dataset.key === state.cur);
    if (i < 0) i = e.key === "ArrowUp" || e.key === "ArrowLeft" ? els.length : -1;
    // In a grid, up and down jump a row; in the list, every arrow steps one.
    const el0 = els[Math.max(0, Math.min(els.length - 1, i))];
    const grid = el0 && el0.parentElement && el0.parentElement.classList.contains("grid");
    let per = 1;
    if (grid && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      const top = el0.offsetTop; per = [...el0.parentElement.children].filter((x) => x.offsetTop === top).length || 1;
    }
    const step = (e.key === "ArrowDown" || e.key === "ArrowRight") ? per : -per;
    const j = Math.max(0, Math.min(els.length - 1, i + step));
    return setCur(els[j].dataset.key, { scroll: true, focus: true });
  }
  if ((e.key === "Delete" || e.key === "F2" || e.key === "Enter" || (mod && e.key.toLowerCase() === "c")) && pg === "search" && sel.length) {
    e.preventDefault();
    return e.key === "Delete" ? deleteEntries(sel) : e.key === "F2" ? renameEntry(sel[0]) : e.key === "Enter" ? runAction("open", sel) : runAction("clip-copy", sel);
  }
  if (!state.share || pg) return;
  if (mod && e.key.toLowerCase() === "a") { e.preventDefault(); return selectAll(); }
  if (mod && e.key.toLowerCase() === "c" && sel.length) { e.preventDefault(); return runAction("clip-copy", sel); }
  if (mod && e.key.toLowerCase() === "x" && sel.length) { e.preventDefault(); return sel.every((f) => writable(f.share)) ? runAction("clip-cut", sel) : toast("Those are in a read-only folder; use Ctrl+C to copy."); }
  if (mod && e.key.toLowerCase() === "v" && state.clip) { e.preventDefault(); return runAction("paste", []); }
  if ((e.key === "Delete" || (e.key === "Backspace" && e.metaKey)) && sel.length) { e.preventDefault(); return deleteEntries(sel); }
  if (e.key === "F2" && sel.length === 1) { e.preventDefault(); return renameEntry(sel[0]); }
  if (e.key === "Enter" && sel.length === 1) { e.preventDefault(); return runAction("open", sel); }
});

// ---- paste files and screenshots into the open folder
// Ctrl+V with files on this computer's clipboard (a screenshot, or files
// copied in Explorer or Finder) uploads them into the folder that's open.
// Stargate's own Copy/Cut (above) comes first when something is waiting there.
function pastedName(f, i) {
  if (f.name && !/^image\.(png|jpe?g|gif|webp)$/i.test(f.name)) return f;
  const d = new Date(), p = (n) => String(n).padStart(2, "0");
  const ext = (f.type.split("/")[1] || "png").replace("jpeg", "jpg");
  const nm = `Screenshot ${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}.${p(d.getMinutes())}.${p(d.getSeconds())}${i ? ` (${i + 1})` : ""}.${ext}`;
  return new File([f], nm, { type: f.type, lastModified: Date.now() });
}
document.addEventListener("paste", (e) => {
  const t = e.target;
  if (t && (t.closest("input, textarea, select, [contenteditable]") || t.isContentEditable)) return;
  const files = [...((e.clipboardData && e.clipboardData.files) || [])];
  if (!files.length) return;
  const pg = parseHash().page;
  if (!state.share || pg || state.share === "@pc") return;
  e.preventDefault();
  if (isView()) return toast("This device can view and save files, but not add them.");
  if (!writable(state.share)) return toast("This folder is read only. Open a folder you can add to, then paste.");
  enqueue(files.map(pastedName), destOf(state.share, state.path));
});

// ---- drag and drop
// Drag files or folders onto any folder: in the listing, in the sidebar or
// in the breadcrumbs. On the same computer that's a move (hold Ctrl to copy);
// to another computer it's a copy (hold Shift to move). Files dragged in from
// your desktop are uploaded into that folder.
const DND = "application/x-stargate";
let dragEntries = null;
document.addEventListener("dragstart", (e) => {
  const el = e.target.closest && e.target.closest("#main [data-key]");
  if (!el) return;
  if (!state.selected.has(el.dataset.key)) selectOnly(el);
  dragEntries = selectedEntries();
  e.dataTransfer.effectAllowed = "copyMove";
  e.dataTransfer.setData(DND, String(dragEntries.length));
  e.dataTransfer.setData("text/plain", dragEntries.map((x) => x.name).join("\n"));
  const ghost = document.createElement("div");
  ghost.className = "drag-ghost";
  ghost.textContent = dragEntries.length === 1 ? dragEntries[0].name : `${dragEntries.length} items`;
  document.body.appendChild(ghost);
  e.dataTransfer.setDragImage(ghost, 12, 12);
  setTimeout(() => ghost.remove(), 0);
});
document.addEventListener("dragend", () => { dragEntries = null; clearDrop(); });
function dropTarget(e) {
  const t = e.target.closest && e.target.closest("[data-drop-share]");
  if (t) return { el: t, dest: destOf(t.dataset.dropShare, t.dataset.dropPath) };
  if (e.target.closest && e.target.closest("#main") && state.share && !parseHash().page) return { el: $("#main"), dest: destOf(state.share, state.path) };
  return null;
}
function clearDrop() { document.querySelectorAll(".drop-on").forEach((x) => x.classList.remove("drop-on")); $("#dropHint").hidden = true; }
function dropKind(entries, dest, e) {
  const sameDev = entries.every((x) => (deviceOf(x.share) || {}).id === (deviceOf(dest.share) || {}).id && !x.share.startsWith("@inbox") === !dest.share.startsWith("@inbox"));
  let kind = sameDev ? (e.ctrlKey || e.altKey ? "copy" : "move") : (e.shiftKey ? "move" : "copy");
  if (kind === "move" && entries.some((x) => !writable(x.share))) kind = "copy";
  return kind;
}
document.addEventListener("dragover", (e) => {
  if (!state.info) return;
  const files = e.dataTransfer.types.includes("Files"), ours = e.dataTransfer.types.includes(DND);
  if (!files && !ours) return;
  e.preventDefault();
  const t = dropTarget(e);
  clearDrop();
  if (!t || !writable(t.dest.share) || (ours && t.el.dataset.key && dragEntries && dragEntries.some((x) => x.key === t.el.dataset.key))) {
    e.dataTransfer.dropEffect = "none";
    return;
  }
  const kind = ours && dragEntries ? dropKind(dragEntries, t.dest, e) : "copy";
  e.dataTransfer.dropEffect = kind;
  t.el.classList.add("drop-on");
  const hint = $("#dropHint");
  hint.textContent = `${files ? "Upload to" : kind === "move" ? "Move to" : "Copy to"} ${destLabel(t.dest)}`;
  hint.hidden = false;
  hint.style.left = Math.min(e.clientX + 16, innerWidth - 260) + "px";
  hint.style.top = (e.clientY + 18) + "px";
});
document.addEventListener("dragleave", (e) => { if (!e.relatedTarget) clearDrop(); });
document.addEventListener("drop", (e) => {
  if (!state.info) return;
  const files = [...(e.dataTransfer.files || [])].filter((f) => f.size || f.type);
  const ours = e.dataTransfer.types.includes(DND);
  if (!files.length && !ours) return;
  e.preventDefault();
  const t = dropTarget(e);
  clearDrop();
  if (!t) return;
  if (!writable(t.dest.share)) return toast("That folder is read only.");
  if (ours && dragEntries) {
    const entries = dragEntries; dragEntries = null;
    if (t.el.dataset.key && entries.some((x) => x.key === t.el.dataset.key)) return;
    return transfer(dropKind(entries, t.dest, e), entries, t.dest);
  }
  if (files.length) enqueue(files, t.dest);
});

// ---- "also on" badges
// After a folder is shown, ask the hub which of its files also exist on
// another device (same content, checked by fingerprint, not just name).
let presenceSeq = 0;
async function loadPresence() {
  const seq = ++presenceSeq, share = state.share, path = state.path;
  state.presence = {};
  if (!share || share === "@inbox" || !((state.info.links || []).some((l) => l.online))) return;
  const files = state.entries.filter((e) => !e.dir && e.size).map((e) => ({ id: e.id, name: e.name, size: e.size, mtime: e.mtime }));
  if (!files.length) return;
  for (let round = 0; round < 12; round++) {
    let r;
    try { r = await postJSON("/api/presence", { share, path, files }); } catch { return; }
    if (seq !== presenceSeq || state.share !== share || state.path !== path) return;
    applyPresence(r.found);
    if (!r.pending && !(r.indexing || []).length) return;
    await new Promise((res) => setTimeout(res, round < 4 ? 1200 : 3000));
  }
}
function applyPresence(found) {
  state.presence = found;
  let n = 0;
  const byDev = {};
  for (const e of state.entries) {
    const where = found[e.id];
    const el = $("#main").querySelector(`[data-id="${CSS.escape(e.id || "")}"] .also`);
    if (!where || !el) continue;
    n++;
    const devs = [...new Map(where.map((w) => [w.dev, w])).values()];
    devs.forEach((w) => { byDev[w.device] = (byDev[w.device] || 0) + 1; });
    el.innerHTML = devs.map((w) => {
      const hue = w.dev === "hub" ? 0 : hueFor(w.dev);
      return `<span class="also-chip hue-${hue}" title="Same file on ${esc(w.device)}: ${esc(w.path)}">${ICONS.check}<span>On ${esc(w.dev === "hub" ? "PC" : w.device)}</span></span>`;
    }).join("");
  }
  const s = $("#folderStats");
  if (s && n) {
    const base = s.dataset.base || s.textContent;
    s.dataset.base = base;
    s.textContent = `${base} · ${Object.entries(byDev).map(([d, k]) => `${k} also on ${d}`).join(", ")}`;
  }
}

/* ------------------------------------------------------------ tabs, theme, view, keys */

function setTab(tab) {
  document.querySelectorAll(".tabbar [data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
}
document.querySelectorAll(".tabbar [data-tab]").forEach((b) => b.addEventListener("click", (e) => {
  const t = b.dataset.tab;
  if (t === "browse") go(null);
  else if (t === "search") location.hash = "#/search";
  else if (t === "transfers") location.hash = "#/transfers";
  else if (t === "more") { e.stopPropagation(); $("#menu").hidden = !$("#menu").hidden; }
}));

function applyTheme(t) {
  if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  else document.documentElement.removeAttribute("data-theme");
  document.querySelectorAll("[data-theme-set]").forEach((b) => {
    b.classList.toggle("on", b.dataset.themeSet === t);
    b.setAttribute("aria-checked", String(b.dataset.themeSet === t));
  });
  phoneTheme();
}

// Inside the Stargate Android app. The app hands the page a few
// phone-only actions (window.StargateApp); its own title bar and ⋮ menu
// go once the page says it has them here, under More › This phone. The
// status bar takes the page's colour. A phone browser has none of this.
const PHONE = typeof window.StargateApp === "object" && window.StargateApp ? window.StargateApp : null;
function phoneTheme() {
  if (!PHONE) return;
  const css = getComputedStyle(document.documentElement);
  const bg = css.getPropertyValue("--background").trim();
  const dark = css.colorScheme.includes("dark") || document.documentElement.getAttribute("data-theme") === "dark"
    || (!document.documentElement.getAttribute("data-theme") && matchMedia("(prefers-color-scheme: dark)").matches);
  try { if (/^#[0-9a-f]{6}$/i.test(bg)) PHONE.theme(bg, dark); } catch { /* an older app */ }
}
function phoneInfo() {
  if (!PHONE) return;
  let i = {};
  try { i = JSON.parse(PHONE.info() || "{}"); } catch { /* an older app */ }
  const note = $("#phoneNote");
  const n = i.uploaded || 0;
  note.hidden = !(i.backup || n);
  note.textContent = !i.backup && n ? `Photo backup is off · ${n.toLocaleString()} file${n === 1 ? "" : "s"} sent from this phone`
    : `Photo backup is on · ${n.toLocaleString()} file${n === 1 ? "" : "s"} sent from this phone${n ? ` (${fmtSize(i.bytes || 0)})` : ""}`
      + (i.last ? ` · last ${fmtStamp(Math.round(i.last / 1000))}` : "");
}
if (PHONE) {
  $("#phoneGroup").hidden = false;
  document.querySelectorAll("[data-phone]").forEach((b) => b.addEventListener("click", () => {
    $("#menu").hidden = true;
    try { PHONE.action(b.dataset.phone); } catch { toast("This needs a newer Stargate app"); }
  }));
  // the numbers are fresh each time the menu opens
  new MutationObserver(() => { if (!$("#menu").hidden) phoneInfo(); }).observe($("#menu"), { attributes: true, attributeFilter: ["hidden"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", phoneTheme);
  const hello = () => { try { PHONE.hello(1); } catch { /* an older app */ } };
  hello();
  addEventListener("load", hello);  // again once loaded: the app may have missed the first
}
applyTheme(localGet("theme") || "system");
document.querySelectorAll("[data-theme-set]").forEach((b) => b.addEventListener("click", (e) => {
  e.stopPropagation();
  localSet("theme", b.dataset.themeSet); applyTheme(b.dataset.themeSet);
}));

document.querySelectorAll("#viewSeg button").forEach((b) => b.addEventListener("click", () => {
  state.view = b.dataset.view; localSet("view", state.view); renderFolder();
}));
// "Group by date": a heading for each day in the grid. Only when sorted
// by date (by name or size, days would be scattered); in a list the dates are a column.
const GROUP_DAYS_HINT = "Sort by date to group by day";
function groupDaysOn() { return state.groupDays && state.sort === "date" && state.view !== "list"; }
function syncGroupDays() {
  const b = $("#groupDaysBtn"), can = state.sort === "date";
  b.hidden = state.view === "list";
  b.classList.toggle("on", state.groupDays && can);
  b.setAttribute("aria-pressed", String(state.groupDays && can));
  b.setAttribute("aria-disabled", String(!can));
  b.dataset.tip = can ? "Group by date" : GROUP_DAYS_HINT;
}
$("#groupDaysBtn").addEventListener("click", () => {
  if (state.sort !== "date") return toast(GROUP_DAYS_HINT);
  state.groupDays = !state.groupDays; localSet("groupDays", state.groupDays ? "1" : "0"); renderFolder();
});

// Global shortcuts: ⌘K or / opens the command palette, ⌘B folds the sidebar, ? lists shortcuts.
document.addEventListener("keydown", (e) => {
  if (!state.info || $("#app").hidden) return;
  const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase();
  if (mod && k === "k") { e.preventDefault(); return $("#cmdk").hidden ? openCmdk() : closeCmdk(); }
  if (mod && e.shiftKey && k === "v") { e.preventDefault(); return openClipboard(); }
  if (anyModal()) return;
  if (mod && k === "b") { e.preventDefault(); return setSide(!$("#app").classList.contains("side-collapsed")); }
  // In a folder, Ctrl+F filters the folder (Ctrl+F again: the browser's own find)
  if (mod && k === "f" && !e.shiftKey && state.share && !parseHash().page && document.activeElement !== $("#ffInput")) { if (ffFocus()) { e.preventDefault(); return; } }
  if (e.target.closest("input, textarea, select, [contenteditable]")) return;
  if (e.key === "/" && !mod) { e.preventDefault(); return openCmdk(); }
  if (e.key === "?" ) { e.preventDefault(); return showShortcuts(); }
});
function showShortcuts() {
  const rows = [[`${MOD}K or /`, "Search and commands"], [`${MOD}F`, "Filter the folder you're in"], [`${MOD}B`, "Fold the sidebar"], ["Enter", "Open the selected item"], ["F2", "Rename"], ["Delete", "Move to the Trash"],
    [`${MOD}A`, "Select everything here"], [`${MOD}C / ${MOD}X / ${MOD}V`, "Copy, cut, paste between folders and devices"], [`${MOD}-click, Shift-click`, "Add to the selection"],
    ["← →", "Previous / next photo"], ["Esc", "Close or clear the selection"]];
  openSheet("Keyboard shortcuts", `<table class="meta keys">${rows.map(([k, v]) => `<tr><th>${esc(v)}</th><td>${k.split(" / ").map((x) => `<kbd>${esc(x)}</kbd>`).join(" ")}</td></tr>`).join("")}</table>`);
}
$("#shortcutsBtn").addEventListener("click", () => { $("#menu").hidden = true; showShortcuts(); });

/* ------------------------------------------------------------ devices & setup */

function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 120) return "just now";
  if (s < 3600) return Math.round(s / 60) + " min ago";
  if (s < 86400) return Math.round(s / 3600) + " h ago";
  return fmtDate(t);
}

async function renderDevices() {
  $("#main").innerHTML = '<p class="empty">Loading…</p>';
  const [{ devices, summary: sum }, { links }] = await Promise.all([api("/api/devices"), api("/api/links")]);
  const mc = (state.me && state.me.cert) || {};
  const dupOf = new Map(((sum && sum.maybe_duplicates) || []).map((x) => [x.id, devices.find((d) => d.id === x.like)]));
  // A phone's shared folders are listed with the phone, not as a linked computer
  const phoneLink = new Map(links.filter((l) => l.phone && !l.remote).map((l) => [l.phone, l]));
  const devRow = (d) => {
    const dup = dupOf.get(d.id), pl = phoneLink.get(d.id);
    return `<div class="row dev-row${dup ? " dup" : ""}"><span class="nm">${esc(d.name)}${d.current ? " (this one)" : ""}
      <span class="badge ${d.role === "view" ? "warn" : "secondary"}">${d.role === "view" ? "View-only" : "Full"}</span>
      ${dup ? `<span class="badge warn">${ICONS.dup}Probably an old copy of “${esc(dup.name)}”</span>` : ""}
      <br><small class="meta">Paired ${fmtDate(d.created)} · last used ${ago(d.last_seen)} · ${esc(d.ip || "")}</small>
      ${pl ? `<br><small class="meta">${ICONS.folder}Shares folders with the hub: ${pl.shares.length ? pl.shares.map(esc).join(", ") : "none chosen yet"} · ${pl.online ? "reachable now" : "out of reach right now"}. Turn this off in the Stargate app on the phone (Settings).</small>` : ""}
      <br><small class="meta">${d.cert ? `${ICONS.ok}Certificate until ${fmtDate(d.cert.expires)}${d.cert.seen ? ` · used ${ago(d.cert.seen)}` : " · not used yet"}` : "No certificate yet"}</small>
      <span class="dev-ctl"><label>What it may do <select data-dev-role="${esc(d.id)}"${d.current ? " disabled" : ""}><option value="full"${d.role === "full" ? " selected" : ""}>Full: everything</option><option value="view"${d.role === "view" ? " selected" : ""}>View-only: look and save</option></select></label>
        <label class="chk"><input type="checkbox" data-dev-clip="${esc(d.id)}"${d.clip ? " checked" : ""}${d.role === "view" ? " disabled" : ""}> Shared clipboard</label>
        <button class="btn xs ghost" data-dev-rename="${esc(d.id)}" data-name="${esc(d.name)}">${ICONS.pencil}Rename</button>
        <button class="btn xs ghost" data-dev-access="${esc(d.id)}">${ICONS.lock}Folder access${d.rules ? ` <span class="badge secondary num">${d.rules}</span>` : ""}</button></span></span>
      <button class="btn ghost" data-revoke="${esc(d.id)}">${d.current ? "Log out" : "Remove"}</button></div>`;
  };
  // Grouped by where each sign-in lives, so a computer you've linked never
  // looks like an extra device just because a browser on it signed in.
  const groups = [];
  const onHub = devices.filter((d) => d.host === "hub");
  groups.push({ title: `${esc((state.info && state.info.name) || "This hub")} · the Gateway`, icon: ICONS.hub, list: onHub, note: "Browsers on the hub computer itself. Opening Stargate here again reuses the same entry." });
  for (const l of links.filter((x) => !x.remote && !x.phone)) {
    const list = devices.filter((d) => d.host === `link:${l.id}`);
    groups.push({ title: `${esc(l.name)} · linked computer`, icon: ICONS.computer, list, note: list.length ? "Browsers on this computer. The computer itself is counted once, below under Linked computers." : "No browser on it has signed in. Its folders show up through the link, which isn't a paired device." });
  }
  const others = devices.filter((d) => !d.host || (d.host.startsWith("link:") && !links.some((l) => `link:${l.id}` === d.host)));
  groups.push({ title: "Shuttles and other browsers", icon: ICONS.phone, list: others, note: "Phones, tablets, and browsers on computers that aren't linked." });
  const lnk = links.filter((x) => !x.remote && !x.phone);
  const phones = others.length, nComp = 1 + lnk.length;
  $("#main").innerHTML = `<div class="page-head"><div><h1>Devices</h1>
      ${lede(`${nComp} computer${nComp === 1 ? "" : "s"} · ${phones} phone${phones === 1 ? "" : "s"} or other browser${phones === 1 ? "" : "s"} · ${devices.length} sign-in${devices.length === 1 ? "" : "s"}`,
        `<p>Each sign-in is one entry. A browser on the hub, or on a computer you've linked, is filed under that computer: opening Stargate there again (from the Start menu or start-windows.bat) signs in the same entry rather than adding a new one. A phone that signs in again with the PIN, from the same browser, also reuses its entry. A pairing code from <b>${esc(N("pair"))}</b> always adds a new entry, so use it for new phones and tablets.</p>
        <p>Entries that look like an older copy of the same phone (same name and kind, unused for two weeks) are marked so you can remove them. Lost a phone? Remove it here: its certificate stops working at once, so it can no longer even connect.</p>
        <p>Changing what a device may do, or its clipboard access, needs your PIN. <b>View-only</b> devices can browse, view, save, share and download as ZIP, but can't change, delete, pair or read the shared clipboard. The hub enforces this, whatever the device's page shows. <b>Shared clipboard</b>: a device with it ticked can read everything on the shared clipboard. New devices start with it off.</p>`)}</div>
      <span class="head-acts"><button class="btn" id="linkNew">${ICONS.computer}Link a computer</button><a class="btn primary" href="#/add-device">${ICONS.phone}${esc(N("pair"))}</a></span></div>
    <div id="linkBox"></div>
    <div class="cols">
      <section>
      ${groups.filter((g) => g.list.length || g.icon !== ICONS.hub).map((g) => `<h2 class="section-title dev-group">${g.icon}<span>${g.title}</span><span class="num">${g.list.length}</span></h2>
        ${g.list.length ? `<div class="rows">${g.list.map(devRow).join("")}</div>` : `<p class="hint dev-note">${g.note}</p>`}`).join("")}
      <h2 class="section-title">Linked computers</h2>
      ${lnk.length ? `<div class="rows">${lnk.map((l) => `<div class="row"><span class="nm">${esc(l.name)} · ${l.online ? "online" : "offline"}
        <br><small class="meta">Linked ${fmtDate(l.created)} · sharing ${l.shares.length ? l.shares.map((n) => `${esc(n)} (${(l.writable || []).includes(n) ? "read-write" : "read only"})`).join(", ") : (l.online ? "no folders yet" : "folders when it's on")}</small></span>
        <button class="btn ghost" data-unlink="${esc(l.id)}">Unlink</button></div>`).join("")}</div>` : `<p class="hint">None yet. A linked computer shows the folders it chooses to share here, read only unless it makes them read-write.</p>`}
      ${state.info && state.info.remote_channel ? `<h2 class="section-title">Remote computers</h2><div id="remoteBox"><p class="hint">Loading…</p></div>` : ""}
      </section>
      <aside class="col-side">
        <section class="panel"><h2>${ICONS.shield}Device certificates <span class="badge ${mc.required ? "secondary" : "warn"}">${mc.required ? "On" : "Off"}</span></h2>
          <p>${mc.required ? "Every device needs its own certificate from this hub to connect. A stolen sign-in is useless without it." : "Devices connect with their sign-in only."}${mc.transition_until ? ` Devices paired earlier can connect without one until ${fmtDate(mc.transition_until)}.` : ""}</p>
          <div class="btn-row"><button class="btn small${mc.required ? " ghost" : " primary"}" id="certsToggle">${mc.required ? "Turn off" : "Turn on"}</button>
          <a class="btn small ghost" href="#/certificate">This device's certificate</a></div></section>
        <section class="panel"><h2>${ICONS.link}${esc(N("guests"))}</h2>${isView() ? "" : `<div class="btn-row"><button class="btn small" data-drop-new>${ICONS.upload}Ask a visitor for files…</button></div>`}<div id="guestList"><p class="hint">Loading…</p></div></section>
      </aside>
    </div>`;
  paintGuests();
  if (state.info && state.info.remote_channel) paintRemote();
  $("#certsToggle").addEventListener("click", async () => {
    const on = !mc.required;
    if (!on && !await confirmDialog("Turn off device certificates?", "Phones and computers then connect with their sign-in only, as before. Certificates already installed keep working if you turn this back on.", "Turn off", true)) return;
    try {
      const r = await postJSON("/api/security", { client_certs: on });
      state.me.cert = r.cert;
      toast(on ? "Device certificates are on" : "Device certificates are off");
      renderDevices();
    } catch (err) { if (err.message) toast(err.message, { type: "error" }); }
  });
  $("#linkNew").addEventListener("click", async () => {
    const r = await postJSON("/api/links/new", {});
    $("#linkBox").innerHTML = `<div class="setup"><h3>On the computer you want to link</h3><ol>
      <li>Copy the Stargate folder onto it (the same download as this PC) and install Python.</li>
      <li>Double-click <b>start-windows.bat</b> (on a Mac, <b>start.command</b>). Stargate opens in the browser on that computer. Choose <b>Join my hub</b>.</li>
      <li>Paste this link code and click <b>Link</b>. It works once, for 10 minutes:
        <span class="copyrow"><input readonly id="linkCode" value="${esc(r.code)}"><button class="btn" data-copy="linkCode">Copy</button></span></li>
      <li>Click <b>Add a folder…</b> for each folder you want to see here. They appear on this hub's Starmap and sidebar.</li></ol>
      <p class="hint">Prefer a terminal? <code>${esc(r.command)}</code></p></div>`;
    $("#linkBox [data-copy]").addEventListener("click", async () => {
      const inp = $("#linkCode");
      try { await navigator.clipboard.writeText(inp.value); toast("Copied"); } catch { inp.select(); toast("Selected. Press Ctrl+C to copy."); }
    });
  });
}
$("#main").addEventListener("click", async (e) => {
  const u = e.target.closest("[data-unlink]");
  if (u) {
    if (!await confirmDialog("Unlink this computer?", "Its folders stop showing up here and its files leave the search index. You can link it again later.", "Unlink", true)) return;
    await postJSON("/api/links/remove", { id: u.dataset.unlink });
    state.info = await api("/api/shares").catch(() => state.info);
    return renderDevices();
  }
  const b = e.target.closest("[data-revoke]");
  if (!b) return;
  await api("/api/devices/revoke", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: b.dataset.revoke }) });
  renderDevices();
});

let pairTimer, pairPoll;
// Pairing a phone or tablet (a shuttle) is "docking". Nothing is made until
// you press the button: a code only exists while you're actually pairing,
// and lasts 5 minutes. The QR sits inside the gate; its nine chevrons
// count the time down, and lock in amber when the device docks.
function dockGate(core) {
  return `<div class="dock-gate">${portalGate(360)}<div class="dock-core">${core}</div></div>`;
}
function dockChevrons(frac) {
  const lit = Math.ceil(Math.max(0, Math.min(1, frac)) * 9 - 0.001);
  $("#main").querySelectorAll(".dock-gate .pg-chev").forEach((c, i) => c.classList.toggle("on", i < lit));
}
async function renderAddDevice(role, make = false) {
  clearInterval(pairTimer); clearInterval(pairPoll);
  role = role === "view" ? "view" : "full";
  const roleSeg = `<div class="seg pair-role" role="radiogroup" aria-label="What the new device may do">
      <button class="${role === "full" ? "on" : ""}" data-pair-role="full" role="radio" aria-checked="${role === "full"}">Full</button>
      <button class="${role === "view" ? "on" : ""}" data-pair-role="view" role="radio" aria-checked="${role === "view"}">View-only</button></div>
    <p class="hint">${role === "view" ? "View-only: it can browse, view, save and download, but can't change or delete anything, pair devices, or read the shared clipboard. Good for a TV, a tablet for the kids, or a visitor's phone." : "Full: it can do everything this device can (owner actions still ask for the PIN)."}</p>`;
  const head = `<div class="page-head"><div><h1>${TH("pair")}</h1><p>Connect a phone or tablet to the Gateway.</p></div></div>`;
  const bindRoles = () => $("#main").querySelectorAll("[data-pair-role]").forEach((b) => b.addEventListener("click", () => renderAddDevice(b.dataset.pairRole)));
  if (!make) {
    $("#main").innerHTML = `<div class="pair">${head}${roleSeg}
      <div class="pair-card docking idle"><div class="pair-sky" aria-hidden="true"></div>
        <p class="placard dock-status">Dock closed · no code</p>
        ${dockGate(`<span class="dock-lock">${ICONS.lock}</span>`)}
        <p class="dock-note">A pairing code lets one device in. It's made only when you press the button, works once, and expires after 5 minutes.</p>
        <button class="btn primary big" id="pairMake">${ICONS.phone}Open the dock · show a code</button></div></div>`;
    $("#pairMake").addEventListener("click", () => renderAddDevice(role, true));
    bindRoles();
    return;
  }
  $("#pairMake") && ($("#pairMake").disabled = true);
  let r;
  try { r = await postJSON("/api/pair/new", { role }); } catch (err) { if (err.message) toast(err.message, { type: "error" }); return renderAddDevice(role); }
  if (parseHash().page !== "add-device") return;
  $("#main").innerHTML = `<div class="pair">${head}${roleSeg}
    <div class="pair-card docking open"><div class="pair-sky" aria-hidden="true"></div>
      <p class="placard dock-status" aria-live="polite">Dock open · waiting for a shuttle</p>
      ${dockGate(r.svg ? `<div class="qr pair-qr">${r.svg}</div>` : `<p class="hint">Install the qrcode package on the PC to show a QR code here. You can still send the link below.</p>`)}
      <h2>Scan with the other device's camera</h2>
      <div class="pair-time"><span>Works once · <b id="pairLeft" class="num">5:00</b> left</span></div>
    </div>
    <p class="hint">Or open this link on the device:</p>
    <input class="link" readonly value="${esc(r.url)}">
    <p><button class="btn" id="pairAgain">${ICONS.refresh}New code</button> <button class="btn ghost" id="pairApp">Pairing the Android app?</button> <button class="btn ghost" id="pairStop">Done</button></p></div>`;
  $("#main .link").addEventListener("focus", (e) => e.target.select());
  $("#pairApp").addEventListener("click", (e) => {
    // The same one-time code as a stargate:// link: the phone's camera opens it in the Stargate app.
    const app = e.target.dataset.on !== "1";
    e.target.dataset.on = app ? "1" : "";
    e.target.textContent = app ? "Pairing a browser instead?" : "Pairing the Android app?";
    $("#main .pair h2").textContent = app ? "Scan with the phone's camera, then open in Stargate" : "Scan with the other device's camera";
    if (r.svg) $("#main .qr").innerHTML = app ? r.app_svg : r.svg;
    $("#main .link").value = app ? r.app_url : r.url;
  });
  $("#pairAgain").addEventListener("click", () => renderAddDevice(role, true));
  $("#pairStop").addEventListener("click", () => renderAddDevice(role));
  bindRoles();
  const total = r.expires_in * 1000, end = Date.now() + total;
  const status = (t) => { const el = $("#main .dock-status"); if (el) el.textContent = t; };
  const tick = () => {
    const el = $("#pairLeft");
    if (!el) { clearInterval(pairTimer); clearInterval(pairPoll); return; }
    const s = Math.max(0, Math.round((end - Date.now()) / 1000));
    el.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    dockChevrons((end - Date.now()) / total);
    if (!s) {
      clearInterval(pairTimer); clearInterval(pairPoll);
      const card = $("#main .pair-card");
      if (card) {
        card.classList.add("expired");
        status("Dock closed · code expired");
        card.querySelector(".dock-core").innerHTML = `<div class="pair-gone"><b>This code has expired</b><button class="btn primary" id="pairRe">Show a new code</button></div>`;
      }
      const re = $("#pairRe"); if (re) re.addEventListener("click", () => renderAddDevice(role, true));
      $("#main .link").value = "";
    }
  };
  // Docked: the chevrons lock in turn, the gate opens, and the device's name shows.
  const docked = (d) => {
    clearInterval(pairTimer); clearInterval(pairPoll);
    const card = $("#main .pair-card");
    if (!card) return;
    const gate = card.querySelector(".pg");
    card.classList.remove("open"); card.classList.add("docked");
    gate.querySelectorAll(".pg-chev").forEach((c) => c.classList.remove("on"));
    gate.classList.add("is-dialing");
    setTimeout(() => gate.classList.add("is-open"), portalQuiet() ? 0 : 420);
    status(`Docked · ${d.name || "a new device"}`);
    card.querySelector(".dock-core").innerHTML = `<div class="dock-done">${ICONS.check}<b>${esc(d.name || "New device")}</b><span>${d.role === "view" ? "View-only" : "Full"} · paired just now</span></div>`;
    card.querySelector("h2").textContent = "Shuttle docked";
    card.querySelector(".pair-time").innerHTML = `<a class="btn primary" href="#/devices">${ICONS.link}See it under Devices</a><button class="btn" id="pairMore">${ICONS.phone}Pair another</button>`;
    $("#pairMore").addEventListener("click", () => renderAddDevice(role, true));
    $("#main .link").value = "";
  };
  tick();
  pairTimer = setInterval(tick, 1000);
  pairPoll = setInterval(async () => {
    if (parseHash().page !== "add-device" || !$("#main .docking.open")) return clearInterval(pairPoll);
    try { const st = await api(`/api/pair/state?id=${encodeURIComponent(r.id)}`); if (st.docked) docked(st); } catch { /* try again */ }
  }, 2000);
}

/* ------------------------------------------------------------ device certificate (mutual TLS) */

function needsCert(me) {
  const c = (me && me.cert) || {};
  return !!(me && me.authed && c.required && !c.present && !c.local && !c.transition_until);
}
function certPlatform() {
  const ua = navigator.userAgent;
  if (/iPhone|iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "ios";
  if (/Android/.test(ua)) return "android";
  if (/Windows/.test(ua)) return "windows";
  if (/Macintosh/.test(ua)) return "mac";
  return "other";
}
const CERT_STEPS = {
  android: `<ol>
    <li>Tap <b>Get my certificate</b> and copy the password it shows.</li>
    <li>Tap <b>Download</b>, then open the downloaded file. If it doesn't open, go to <b>Settings › Security › More security settings › Encryption &amp; credentials › Install a certificate › VPN &amp; app user certificate</b> and pick it.</li>
    <li>Paste the password. Keep the name it suggests and tap <b>OK</b>.</li>
    <li>Close Chrome completely (swipe it away in recent apps) and open Stargate again. When Chrome asks which certificate to use, pick <b>Stargate device</b> and tap <b>Select</b>.</li></ol>`,
  ios: `<ol>
    <li>Tap <b>Get my certificate</b> and copy the password it shows.</li>
    <li>Tap <b>Download</b>, then <b>Allow</b>.</li>
    <li>Open <b>Settings</b>, tap <b>Profile Downloaded</b> (or <b>General › VPN &amp; Device Management</b>), tap the Stargate profile, then <b>Install</b>. Type your passcode, then paste the password.</li>
    <li>Close Safari completely and open Stargate again. If Safari asks for a certificate, pick <b>Stargate device</b>.</li></ol>`,
  windows: `<ol>
    <li>Click <b>Get my certificate</b> and copy the password it shows.</li>
    <li>Click <b>Download</b>, then open the downloaded file. Choose <b>Current User</b>, click <b>Next</b> twice, paste the password, then <b>Next</b> and <b>Finish</b>.</li>
    <li>Close every Chrome or Edge window and open Stargate again. When asked, pick <b>Stargate device</b> and click <b>OK</b>.</li></ol>
    <p class="hint">Firefox keeps its own list: Settings › Privacy &amp; Security › View Certificates › Your Certificates › Import.</p>`,
  mac: `<ol>
    <li>Click <b>Get my certificate</b> and copy the password it shows.</li>
    <li>Click <b>Download</b>, then open the downloaded file. Keychain Access asks for the password: paste it and add the certificate to the <b>login</b> keychain.</li>
    <li>Quit the browser (⌘Q) and open Stargate again. Pick <b>Stargate device</b> when asked, and <b>Always Allow</b> if your Mac asks to use the key.</li></ol>`,
  other: `<ol>
    <li>Click <b>Get my certificate</b> and copy the password it shows.</li>
    <li>Download the file and import it into your browser's own certificates ("Your certificates"), with the password.</li>
    <li>Restart the browser and open Stargate again. Pick <b>Stargate device</b> when asked.</li></ol>`,
};
async function renderCertificate() {
  $("#backBtn").hidden = !state.info;
  $("#uploadFab").hidden = true;
  const me = await fetch("/api/me").then((r) => r.json()).catch(() => ({}));
  state.me = me;
  const c = me.cert || {};
  let status;
  if (c.local) status = `<p>You're on the hub's own computer, which doesn't need a certificate. Use this page on your phone or other computers.</p>`;
  else if (c.present) status = `<p class="ok-line">${ICONS.ok}This device is using its certificate${c.expires ? `, valid until ${fmtDate(c.expires)}` : ""}.</p>`;
  else if (c.have) status = `<p>This device has a certificate, but the browser didn't send it this time. Close the browser completely, open Stargate again, and pick <b>Stargate device</b> when asked. Lost it? Get a new one below.</p>`;
  else status = `<p><b>One more step.</b> This device needs its own certificate from your hub. With it, only your devices can even connect to the hub, so a stolen sign-in is useless on its own.</p>`;
  const off = c.required ? "" : `<p class="hint">Device certificates are turned off on this hub, so this is optional.</p>`;
  const soon = c.transition_until && !c.present ? `<p class="hint">Until ${fmtDate(c.transition_until)} this device can still connect without it.</p>` : "";
  $("#main").innerHTML = `<div class="setup cert-page">
    <h2>This device's certificate</h2>${status}${off}${soon}
    ${c.local ? "" : `${CERT_STEPS[certPlatform()]}
    <div id="certBox"><p><button class="btn primary" id="certGet">${ICONS.shield}Get my certificate</button></p></div>
    <p class="hint">The file is made for this device only and protected by the password. It can be downloaded for 15 minutes.
      ${c.can_get ? "" : "Getting a new one asks for your PIN, and the old one stops working once the new one is in use."}
      Lost the phone? Remove it under Devices and its certificate stops working at once.</p>`}
    ${me.authed ? "" : `<p class="hint">Not signed in on this device. <a href="#/">Sign in</a> first.</p>`}</div>`;
  const get = $("#certGet");
  if (!get) return;
  get.addEventListener("click", async () => {
    get.disabled = true;
    try {
      const r = await postJSON("/api/cert/new", {});
      $("#certBox").innerHTML = `<div class="cert-pass"><small>Password for the file (shown only now)</small>
          <span class="copyrow"><input readonly id="certPw" class="pw num" value="${esc(r.password)}"><button class="btn" data-copy-pw>Copy</button></span></div>
        <p><a class="btn primary" href="${esc(r.url)}" download="${esc(r.file)}">${ICONS.download || ""}Download ${esc(r.file)}</a></p>
        <p class="hint">Then follow the steps above. Valid for ${Math.round(r.valid_days / 365)} years.</p>`;
      $("#certBox [data-copy-pw]").addEventListener("click", async () => {
        const inp = $("#certPw");
        try { await navigator.clipboard.writeText(inp.value); toast("Copied"); } catch { inp.select(); toast("Selected. Copy it now."); }
      });
    } catch (err) {
      get.disabled = false;
      if (err.message) toast(err.message, { type: "error" });
    }
  });
}

function renderSetup() {
  $("#backBtn").hidden = false;
  $("#uploadFab").hidden = true;
  const secure = location.protocol === "https:";
  const ios = /iPhone|iPad/.test(navigator.userAgent), android = /Android/.test(navigator.userAgent);
  let steps;
  if (ios) steps = `<ol>
      <li>Tap <b>Download certificate</b> below, then <b>Allow</b>.</li>
      <li>Open <b>Settings › General › VPN &amp; Device Management</b>, tap <b>Stargate</b>, then <b>Install</b>.</li>
      <li>Open <b>Settings › General › About › Certificate Trust Settings</b> and switch <b>Stargate local CA</b> on.</li>
      <li>Reload this page. The warning is gone and the Share button works.</li></ol>`;
  else if (android) steps = `<ol>
      <li>Tap <b>Download certificate</b> below.</li>
      <li>Open <b>Settings</b> and search for <b>CA certificate</b> (usually under Security › Encryption &amp; credentials › Install a certificate).</li>
      <li>Choose <b>CA certificate</b>, tap <b>Install anyway</b>, and pick the downloaded file.</li>
      <li>Close and reopen this page in Chrome.</li></ol>`;
  else if (/Windows/.test(navigator.userAgent)) steps = `<ol>
      <li><b>On the PC running the hub:</b> open <b>Menu › This computer</b>, click <b>Trust Stargate's certificate</b> and answer <b>Yes</b> when Windows asks.</li>
      <li><b>On another Windows PC:</b> click <b>Download certificate</b> below and open the file. Click <b>Install Certificate…</b>, choose <b>Current User</b>, then <b>Place all certificates in the following store › Browse › Trusted Root Certification Authorities</b>, then <b>Next › Finish</b> and <b>Yes</b>. (Leaving it on "Automatically select" puts it in the wrong place and the warning stays.)</li>
      <li>Close the browser completely and open it again: every window, and check Edge or Chrome isn't still running in the system tray. Then come back to this page.</li>
      <li><b>Firefox</b> keeps its own list: Settings › Privacy &amp; Security › Certificates › View Certificates › Authorities › Import, pick the downloaded file and tick <b>Trust this CA to identify websites</b>.</li></ol>`;
  else if (/Mac OS X|Macintosh/.test(navigator.userAgent)) steps = `<ol>
      <li><b>On the Mac running the hub:</b> open <b>Menu › This computer</b> and click <b>Trust Stargate's certificate</b>. Otherwise click <b>Download certificate</b> below and open the file: it goes into Keychain Access.</li>
      <li>In Keychain Access, double-click <b>Stargate local CA</b>, open <b>Trust</b> and set <b>When using this certificate</b> to <b>Always Trust</b>.</li>
      <li>Quit the browser completely and open it again.</li></ol>`;
  else steps = `<ol>
      <li>Click <b>Download certificate</b> below and add it to your system's or browser's trusted certificate authorities (in Chrome: Settings › Privacy and security › Security › Manage certificates › Authorities › Import).</li>
      <li>Close the browser completely and open it again.</li></ol>`;
  $("#main").innerHTML = `<div class="setup">
    <h2>Make this device trust your hub</h2>
    <p>Your hub encrypts everything with its own certificate. Your device doesn't know that certificate yet, which is why the browser warned you.
      Installing it once removes the warning and turns on the one-tap Share button.</p>
    ${secure ? "" : `<p class="error">This page was opened without https. Use the https:// address shown on your PC.</p>`}
    ${steps}
    <p><a class="btn primary" href="/ca.crt" download>Download certificate</a></p>
    <p class="hint">This certificate only works for addresses on your home network, so it can't be used to read your traffic to other websites.
      You can delete it any time in the same settings screen.</p>
    <p class="hint" id="caFp" hidden></p></div>`;
  caFingerprint().then((fp) => {
    const el = $("#caFp");
    if (fp && el) { el.hidden = false; el.innerHTML = `Its fingerprint (SHA-256), the same as on your recovery sheet:<br><span class="num fp-small">${fp.match(/.{2}/g).join(":")}</span>`; }
  });
}
// The hub's certificate authority, fingerprinted in this browser the same way
// the hub does (SHA-256 of the certificate), to compare with the recovery sheet.
async function caFingerprint() {
  try {
    if (!crypto.subtle) return null;
    let der = new Uint8Array(await (await fetch("/ca.crt", { cache: "no-store" })).arrayBuffer());
    const pem = new TextDecoder().decode(der.slice(0, 40)).startsWith("-----BEGIN") ? new TextDecoder().decode(der) : "";
    if (pem) {  // the hub serves DER; PEM is handled too
      const b64 = (pem.match(/-----BEGIN CERTIFICATE-----([\s\S]+?)-----END CERTIFICATE-----/) || [])[1];
      if (!b64) return null;
      der = Uint8Array.from(atob(b64.replace(/\s+/g, "")), (c) => c.charCodeAt(0));
    }
    const h = new Uint8Array(await crypto.subtle.digest("SHA-256", der));
    return [...h].map((b) => b.toString(16).padStart(2, "0")).join("").toUpperCase();
  } catch { return null; }
}

/* ------------------------------------------------------------ landing zone */

const LANDING_STATUS = { waiting: "Waiting to be checked", scanning: "Being checked now", blocked: "Blocked: virus found",
  held: "Held: not checked", error: "Held: check failed" };
/* ------------------------------------------------------------ switching the hub */

// A linked computer asked to become the hub (the Stargate app › Make this
// computer the hub). It only goes ahead when the code shown there is typed here.
function approveHandover() {
  const h = state.info && state.info.handover;
  if (!h) return toast("Nothing to approve", { type: "info", desc: "The request expired or was cancelled." });
  const body = openSheet("Approve hub switch", `<form class="off-form" id="hoForm">
    <p><b>${esc(h.name)}</b> asked to become the hub. If you started this on that computer, type the 6-digit code it shows.</p>
    <ul class="ho-list"><li>Your PIN, paired phones and computers, offload rules and waiting transfers move to ${esc(h.name)}.</li>
      <li><b>${esc(state.info.name)}</b> becomes a linked computer and keeps sharing its folders (read-write).</li>
      <li>Phones signed in here are sent on to the new hub the next time they open this address.</li>
      ${h.cloud ? `<li>Google Drive sign-ins don't move: ${esc(state.info.name)} signs out of Google, and you can sign in again on ${esc(h.name)} under Cloud accounts.</li>` : ""}</ul>
    <label class="field"><span>Code from ${esc(h.name)}</span><input id="hoCode" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="123 456" class="ho-code"></label>
    <div class="row-actions"><button type="button" class="btn ghost danger" id="hoNo">Decline</button><span class="grow"></span><button class="btn primary">${ICONS.ok}Approve</button></div></form>`);
  body.querySelector("#hoCode").focus();
  body.querySelector("#hoNo").addEventListener("click", async () => {
    await postJSON("/api/handover/decline", {}).catch(() => {});
    closeSheet(); toast("Declined"); state.info.handover = null; renderHome();
  });
  body.querySelector("#hoForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const r = await postJSON("/api/handover/approve", { code: body.querySelector("#hoCode").value });
      closeSheet(); state.info.handover = null; { const ph = parseHash(); if (!ph.page && !ph.share) renderHome(); }
      toast(`Moving the hub to ${r.name}…`, 15000, { type: "loading", desc: "This page reconnects to the new hub in a few seconds." });
      setTimeout(() => { location.href = location.origin + "/"; }, 9000);
    } catch (err) { toast(err.message, { type: "error" }); }
  });
}
document.addEventListener("click", (e) => { if (e.target.closest("[data-handover]")) approveHandover(); });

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
  html += scrubCard(d.scrub);
  html += offloadCard(state.offload);
  html += viewCacheCard(d.devices);
  html += workingCard(d.working);
  html += offloadReportsCard(d.offload_reports);
  html += `</aside></div>`;
  $("#main").innerHTML = html;
  sizeMeters($("#main"));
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
  "settings.certificates": "changed device certificates", "settings.keep_awake": "changed keep awake", "settings.limit": "set a folder limit", "settings.originals": "changed what happens to originals",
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

boot();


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
// While it gets ready or works through the photos, the line keeps up (only the line: the page isn't redrawn).
function smartWatch(seq) {
  clearTimeout(state.smartTimer);
  state.smartTimer = setTimeout(async () => {
    if (seq !== compSeq || parseHash().page !== "computer") return;
    let s; try { s = await api("/api/local/status"); } catch { return smartWatch(seq); }
    const t = $("#smartTxt"); if (!t || seq !== compSeq) return;
    t.innerHTML = smartLine(s.smart);
    const sm = s.smart || {};
    if (sm.state === "setting up" || (sm.state === "ready" && sm.done < sm.total)) smartWatch(seq);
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
        ${sw("keep_medium", s.keep_medium, "Keep medium images", s.keep_medium ? "Photos open at once: screen-size copies are kept, encrypted (about 15% of the photos' size). Turning this off deletes them." : "Off. Photos are resized each time you open them.")}
        ${sw("smart", s.smart && s.smart.state !== "off", "Smart search", `<span id="smartTxt">${smartLine(s.smart)}</span>`)}
        ${sw("client_certs", s.client_certs, "Device certificates", "Anything without its own certificate is refused. Leave on.")}
        ${sw("keep_awake", s.keep_awake, "Keep awake during work", keepAwakeLine(s), !(s.keep_awake_now && s.keep_awake_now.supported) && !s.keep_awake)}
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
