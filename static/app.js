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
  similar: '<svg viewBox="0 0 24 24"><rect x="3" y="7" width="12" height="12" rx="2"/><path d="M8 4h11a2 2 0 012 2v11"/><path d="M5.5 16l3-3 2.5 2.5 1.5-1.5 2 2"/></svg>',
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
  if (!i.away) html += `<div id="memSlot"></div>`;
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
  mountMemories();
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
  if (meta.text_in_photo) {
    html += `<h3 class="meta-title">Text in this photo</h3><pre class="meta-ocr" id="infoOcr">${esc(meta.text_in_photo)}</pre>
      <p><button class="btn small" id="ocrCopy">${ICONS.copy || ""}Copy the text</button></p><p class="hint">Read on the hub by Text in photos, so search can find it. It may have mistakes.</p>`;
  }
  if (meta.has_private && meta.purgeable) {
    html += `<p><button class="btn danger" id="purgeBtn">Purge hidden details from this file</button></p>
      <p class="hint">Removes location, camera, dates and app data from the file on your PC. The picture itself isn't touched. This can't be undone.</p>`;
  } else if (meta.has_private && meta.remote) {
    html += `<p class="hint">To purge these details, open Stargate on ${esc(pc)} itself, or Copy to PC first.</p>`;
  } else if (meta.has_private) {
    html += `<p class="hint">Purging works for JPEG and PNG files. Other types can't be cleaned without changing the picture.</p>`;
  }
  if (!meta.remote && !entry.dir && !isRemote(entry.share) && entry.share !== "@pc") html += `<div id="infoVersions"></div>`;
  const body = $("#sheetBody");
  body.innerHTML = html;
  if (body.querySelector("#infoVersions")) loadVersions(entry);
  const oc = body.querySelector("#ocrCopy");
  if (oc) oc.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(meta.text_in_photo); toast("Copied the text.", { type: "success" }); }
    catch { toast("Couldn't copy here. Select the text and copy it instead."); }
  });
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

// Older versions of a file on the hub: kept when it was replaced or saved
// over (Replace, a wormhole, the editor, the network drive).
const WHY = { replaced: "Replaced", edited: "Before an edit", drive: "Saved over on the network drive", "before restore": "Before a restore" };
async function loadVersions(entry) {
  const box = $("#infoVersions");
  let r;
  try { r = await postJSON("/api/versions", { share: entry.share, path: entry.rel }); }
  catch { return; }
  if (!box.isConnected) return;
  const list = r.versions || [];
  if (!list.length) {
    box.innerHTML = r.on ? `<h3 class="meta-title">Versions</h3><p class="hint">No older versions. When this file is replaced or saved over, the one before is kept here for ${r.days || 30} days.</p>` : "";
    return;
  }
  const can = writable(entry.share) && !isView();
  box.innerHTML = `<h3 class="meta-title">Versions <span class="muted num">${list.length}</span></h3><div class="rows ver-rows">` + list.map((v) =>
    `<div class="row ver-row"><span class="nm">${esc(fmtWhen(v.at))}<span class="where">${esc(WHY[v.why] || "Older version")}${v.by ? ` · ${esc(v.by)}` : ""} · <span class="num">${fmtSize(v.size)}</span></span></span>
      <a class="btn small ghost" href="/api/versions/file?v=${encodeURIComponent(v.id)}" download>${ICONS.save}Save</a>
      ${can ? `<button class="btn small" data-ver="${esc(v.id)}">${ICONS.undo || ICONS.refresh}Put back</button>` : ""}</div>`).join("") +
    `</div><p class="hint">Putting one back keeps the file as it is now as a version too. Versions go to the Recycle Bin after ${r.days || 30} days.</p>`;
  box.onclick = async (e) => {
    const b = e.target.closest("[data-ver]");
    if (!b) return;
    if (!await confirmDialog("Put this version back?", `“${entry.name}” as it is now is kept as a version, so you can change your mind.`, "Put back")) return;
    b.disabled = true;
    try {
      await postJSON("/api/versions/restore", { share: entry.share, path: entry.rel, version: b.dataset.ver });
      forget(entry);
      toast("Older version put back", { type: "success" });
      loadVersions(entry);
      refreshView();
    } catch (err) { toast(err.message, { type: "error" }); b.disabled = false; }
  };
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
  { id: "similar", icon: "similar", title: "Similar photos", sub: "Bursts and near-identical shots", view: "similar" },
  { id: "places", icon: "pin", title: "Places", sub: "Photos by where they were taken", view: "places" },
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
  if (st.view === "places") return paintPlaces(seq);
  if (SBAND.q !== st.q) { SBAND.q = st.q; SBAND.all = false; }
  try { r = await searchApi({ q: st.q, view: st.view, sort: st.sort, limit: 200, smart_limit: SBAND.all ? 500 : 50 }); }
  catch (err) { if (seq === S.seq) box.innerHTML = emptyState(ICONS.bad, "Search didn't work", esc(err.message)); return; }
  if (seq !== S.seq || !$("#sResults")) return;
  S.last = r;
  if (st.view === "dups") return paintDups(r);
  if (st.view === "similar") return paintSimilar(r);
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
// Similar photos: sets of photos that look nearly the same and were taken
// close together. The hub suggests one to keep in each set (the sharpest,
// then the biggest); "Keep" can be ticked on any of them, and the others go
// to the Trash, with Undo, through the usual delete.
const SIM = { groups: [] };
function paintSimilar(r) {
  $("#sChips").innerHTML = ""; $("#sFilters").innerHTML = "";
  const box = $("#sResults");
  if (r.smart !== "ready") {
    box.innerHTML = emptyState(ICONS.similar, r.smart === "off" ? "Similar photos needs smart search" : "Smart search is getting ready",
      r.smart === "off" ? "Turn on Smart search under Menu › This computer. It looks at each photo on this PC, and then similar shots can be found here."
        : esc(r.message || "Try again in a moment."));
    return;
  }
  const all = [];
  SIM.groups = (r.groups || []).map((g) => {
    const list = g.files.map(searchEntry); all.push(...list);
    return { list, keep: new Set(list.filter((e) => e.keep).map((e) => e.key)) };
  });
  state.shown = new Map(all.map((e) => [e.key, e]));
  state.media = all.filter((e) => e.kind === "image" && e.online !== false);
  const freeable = (r.groups || []).reduce((n, g) => n + g.freeable, 0);
  let html = `<div class="res-head"><span><b class="fg">${SIM.groups.length.toLocaleString()} set${SIM.groups.length === 1 ? "" : "s"} of similar photos</b>${freeable ? ` · ${fmtSize(freeable)} could be freed` : ""}${r.total > SIM.groups.length ? ` · showing the first ${SIM.groups.length}` : ""}</span><span class="grow"></span>
    ${SIM.groups.length > 1 && !isView() ? `<button class="btn small" data-sim-all>${ICONS.trash}Clean up every set</button>` : ""}</div>`;
  if (r.progress) html += `<p class="sband-note">${ICONS.info}<span>Still looking at photos: <span class="num">${r.progress.done.toLocaleString()}</span> of <span class="num">${r.progress.total.toLocaleString()}</span>. More sets may show up.</span></p>`;
  if (!SIM.groups.length) html += emptyState(ICONS.similar, "No similar photos found", "Photos that look nearly the same and were taken within a few minutes of each other show up here, such as bursts and retakes.");
  SIM.groups.forEach((g, gi) => {
    html += `<section class="sim-group" data-sim="${gi}"><div class="dup-head">${ICONS.similar}<b>${g.list.length} photos</b><span>${esc(fmtDate(g.list[0].taken || g.list[0].mtime))} · ${esc(g.list[0].device)}</span><span class="grow"></span>
      ${isView() ? "" : `<button class="btn small ghost" data-sim-clean="${gi}">${ICONS.trash}Move the others to the Trash</button>`}</div>
      <div class="sim-row">${g.list.map((e) => simItem(e, g)).join("")}</div></section>`;
  });
  html += `<p class="idx-note">${ICONS.info}<span>The suggested photo is the sharpest of the set (measured on this hub's photos), then the biggest. Photos go to the Trash, where you can put them back for 30 days.</span></p>`;
  box.innerHTML = html;
  tlSoon();
  box.onclick = (ev) => {
    const k = ev.target.closest("[data-sim-keep]");
    if (k) {
      ev.stopPropagation();
      const g = SIM.groups[+k.closest("[data-sim]").dataset.sim];
      const key = k.dataset.simKeep;
      if (g.keep.has(key)) { if (g.keep.size > 1) g.keep.delete(key); else return toast("Keep at least one photo of the set", { type: "info" }); }
      else g.keep.add(key);
      k.closest(".sim-group").querySelectorAll("[data-sim-keep]").forEach((b) => {
        const on = g.keep.has(b.dataset.simKeep);
        b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); b.closest(".sim-item").classList.toggle("keep", on);
      });
      return;
    }
    const c = ev.target.closest("[data-sim-clean]");
    if (c) return simClean([SIM.groups[+c.dataset.simClean]]);
    if (ev.target.closest("[data-sim-all]")) return simClean(SIM.groups, true);
  };
}
function simItem(e, g) {
  const on = g.keep.has(e.key);
  return `<div class="sim-item${on ? " keep" : ""}">${tlineTile(e)}
    <button class="sim-keep${on ? " on" : ""}" data-sim-keep="${esc(e.key)}" aria-pressed="${on}">${ICONS.check}Keep</button>
    <small class="muted num">${fmtSize(e.size)}</small></div>`;
}
async function simClean(groups, ask) {
  const gone = groups.flatMap((g) => g.list.filter((e) => !g.keep.has(e.key)));
  if (!gone.length) return toast("Nothing to clean up: every photo is ticked Keep", { type: "info" });
  if (ask && !await confirmDialog(`Move ${gone.length} photos to the Trash?`, `From ${groups.length} sets, keeping the photos ticked Keep. You can put them back from the Trash for 30 days.`, "Move to the Trash", true)) return;
  deleteEntries(gone);
}
// Places: photos grouped by the town they were taken in, worked out on the
// hub from its own list of towns (off until turned on under This computer).
async function paintPlaces(seq, place) {
  $("#sChips").innerHTML = ""; $("#sFilters").innerHTML = "";
  const box = $("#sResults");
  let r;
  try { r = await api("/api/places" + (place ? "?place=" + encodeURIComponent(place) : "")); }
  catch (err) { if (seq === S.seq) box.innerHTML = emptyState(ICONS.bad, "Couldn't read places", esc(err.message)); return; }
  if (seq !== S.seq || !$("#sResults")) return;
  if (!r.on) {
    box.innerHTML = emptyState(ICONS.pin, "Places is off", "Turn on Places under Menu › This computer. The hub then reads where each photo was taken and names the town from its own list. Nothing is sent anywhere.",
      isView() ? "" : `<a class="btn" href="#/computer">${ICONS.hub}This computer</a>`);
    return;
  }
  if (place) {
    const list = (r.files || []).map(searchEntry);
    state.shown = new Map(list.map((e) => [e.key, e]));
    state.media = list.filter((e) => (e.kind === "image" || e.kind === "video") && e.online !== false);
    box.innerHTML = `<div class="res-head"><button class="btn ghost small" data-place-back>${ICONS.chev}All places</button><span><b class="fg">${esc(place)}</b> · <span class="num">${list.length.toLocaleString()}</span> photo${list.length === 1 ? "" : "s"}</span></div>
      <div class="sband-row place-grid">${list.map((e) => tlineTile(e)).join("")}</div>`;
    tlSoon();
  } else {
    const ps = r.places || [];
    const covers = ps.map((p) => searchEntry(p.cover));
    state.shown = new Map(covers.map((e) => [e.key, e]));
    box.innerHTML = `<div class="res-head"><span><b class="fg">${ps.length.toLocaleString()} place${ps.length === 1 ? "" : "s"}</b>${r.reading ? ` · still reading <span class="num">${r.reading.toLocaleString()}</span> files` : ""}</span></div>` +
      (ps.length ? `<div class="place-cards">${ps.map((p, n) => `<button class="place-card" data-place="${esc(p.place)}"><span class="place-img">${covers[n].kind === "image" && covers[n].online !== false ? `<img loading="lazy" decoding="async" alt="" src="${thumbUrl(covers[n])}">` : ICONS.pin}</span>
        <span class="place-nm"><b>${esc(p.place)}</b><small class="muted num">${p.count.toLocaleString()} photo${p.count === 1 ? "" : "s"}</small></span></button>`).join("")}</div>`
        : emptyState(ICONS.pin, "No places yet", "Photos with a location (most phone photos) show up here once the hub has read them. Photos sent without their location have none."));
  }
  box.onclick = (e) => {
    const b = e.target.closest("[data-place]");
    if (b) { e.preventDefault(); return paintPlaces(++S.seq, b.dataset.place); }
    if (e.target.closest("[data-place-back]")) return paintPlaces(++S.seq);
  };
}
// On this day, on the home page: photos taken on today's date in earlier years.
async function mountMemories() {
  const slot = $("#memSlot");
  if (!slot) return;
  let r;
  try { r = await api("/api/memories"); } catch { return; }
  if (!slot.isConnected || !(r.years || []).length) return;
  const all = [];
  const html = r.years.map((y) => {
    const list = y.files.map(searchEntry); all.push(...list);
    return `<div class="mem-year"><div class="mem-h"><b>${y.ago === 1 ? "A year ago" : `${y.ago} years ago`}</b><span class="muted num">${y.year} · ${y.count.toLocaleString()}</span></div>
      <div class="mem-row">${list.slice(0, 12).map((e) => tlineTile(e)).join("")}</div></div>`;
  }).join("");
  state.shown = new Map([...(state.shown || new Map()), ...all.map((e) => [e.key, e])]);
  slot.innerHTML = `<section class="card mem-card" aria-label="On this day"><div class="mem-top">${ICONS.clock}<b>On this day</b><span class="muted">${esc(new Date().toLocaleDateString(undefined, { day: "numeric", month: "long" }))}</span></div>${html}</section>`;
  slot.onclick = (e) => {
    const t = e.target.closest("[data-key]");
    if (!t) return;
    const x = all.find((m) => m.key === t.dataset.key);
    if (!x) return;
    e.preventDefault(); e.stopPropagation();
    openResult(x, all);
  };
  tlSoon();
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
    $("#main").innerHTML = emptyState(ICONS.upload, "The share didn't come through", "It may have expired before this page opened, or the browser restarted Stargate's offline helper. Share from the other app again. If it keeps happening, open Stargate first, then share.", `<a class="btn" href="#/">Home</a>`);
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
  zip: "archive", "zip-here": "archive", newtext: "file", edit: "pencil", fav: "star", "album-add": "album", guest: "guest", "guest-here": "guest", "guest-once": "link", "friend-send": "send", proton: "cloud",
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
    ${friendSendOffered(entries) ? ctxBtn("friend-send", "Send to a friend…") : ""}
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
    case "friend-send": return friendSendDialog(entries);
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
      ${d.paused ? `<br><span class="guard-note">${ICONS.note}<span>Its network drive is paused: it saved over, renamed or deleted <span class="num">${(d.paused.count || 0).toLocaleString()}</span> files in a few minutes (${esc(ago(d.paused.at))}). Check that computer, then allow it again. Deleted files are in the Trash; files it saved over have their older version in Info.</span>
        <button class="btn xs" data-guard-resume="${esc(d.id)}">Allow again</button></span>` : ""}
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
        ${isView() ? "" : `<section class="panel"><h2>${ICONS.send}Friends</h2><div id="friendsBox"><p class="hint">Loading…</p></div></section>`}
      </aside>
    </div>`;
  paintGuests();
  paintFriends();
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
  const g = e.target.closest("[data-guard-resume]");
  if (g) {
    if (!await confirmDialog("Allow this device to change files again?", "Only if you've checked that computer and know why it changed so many files.", "Allow again")) return;
    try { await postJSON("/api/guard/resume", { dev: g.dataset.guardResume }); toast("Its network drive can change files again", { type: "success" }); }
    catch (err) { toast(err.message, { type: "error" }); }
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
