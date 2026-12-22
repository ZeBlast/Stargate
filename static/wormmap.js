/* Stargate: the wormhole map.

   The Wormholes page as a canvas. Each box is a place files can come from
   or go to: a device (the Gateway, a planet, a star) with a row per shared
   folder, a cargo pod (an external drive, wherever it's plugged in), a
   shuttle's camera roll (a phone), or one folder further down. Each line
   is a real wormhole (a pipeline on the hub): drag from one row to another
   to make one, click a line to change it.

   Only where the boxes sit is new: it's saved on the hub with the rest of
   its settings ("wormhole_map"), never anywhere else. Everything a line
   does is the same pipeline the list view shows and edits.

   Loaded on demand by app.js and uses its helpers (esc, ICONS, api,
   postJSON, toast, devices, writable, editPipeline, plWhen, plWhat, ...). */
(() => {
  "use strict";
  const W = 236, HEAD = 56, ROW = 34, FOOT = 8;
  const DND_WM = "application/x-stargate-wm";
  const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const pkey = (share, path) => `${share}\n${path || ""}`;
  const TRIG_ICON = { drive: "usb", device: "computer", phone: "phone", folder: "folder", schedule: "clock", manual: "plane" };
  const TRIG_WORD = { drive: "Drive plugged in", device: "Comes online", phone: "Phone home", folder: "Files added", schedule: "Schedule", manual: "Run now only" };
  let M = null;

  /* ---------------------------------------------------------------- model */

  function driveId(share) { const m = /^@drive:(vol-[0-9a-z-]+)$/.exec(share || ""); return m ? m[1] : null; }
  function lastSeg(path) { return String(path || "").split("/").filter(Boolean).pop() || ""; }
  function placeText(share, path) {
    const vid = driveId(share);
    const base = vid ? (((M && M.data.drives) || []).find((d) => d.id === vid) || { name: "Drive" }).name : shareLabel(share);
    return [base, ...(path ? path.split("/").filter(Boolean) : [])].join(" › ");
  }
  function isBack(p, other) {
    const a = / \(back\)$/.test(p.name || ""), b = / \(back\)$/.test(other.name || "");
    return a !== b ? a : p.id > other.id;
  }
  // The two halves of a two-way wormhole, and which one the map draws.
  function pairsOf(ps) {
    const byId = new Map(ps.map((p) => [p.id, p])), back = new Map(), skip = new Set();
    for (const p of ps) {
      const o = p.pair && byId.get(p.pair);
      if (!o || o.pair !== p.id) continue;
      if (isBack(p, o)) skip.add(p.id); else back.set(p.id, o);
    }
    return { back, skip };
  }
  function statusOf(ps) {
    ps = ps.filter(Boolean);
    const failed = (p) => !!p.paused || (p.last && !p.last.dry && (p.last.status === "failed" || p.last.failed > 0));
    if (ps.some((p) => p.running && p.running.status === "running")) return "run";
    if (ps.some(failed)) return "fail";
    if (ps.some((p) => p.running)) return "wait";
    if (ps.every((p) => p.enabled === false)) return "off";
    if (ps.some((p) => p.needs_review)) return "review";
    if (ps.some((p) => p.waiting)) return "wait";
    return "ok";
  }
  const STATUS_WORD = { run: "Moving", fail: "Failed", wait: "Waiting", off: "Off", review: "Needs a look", ok: "Ready" };

  function build(d) {
    const devs = devices(), nodes = new Map();
    const add = (n) => { if (!nodes.has(n.key)) nodes.set(n.key, n); return nodes.get(n.key); };
    const devNode = (id) => {
      const dv = devs.find((x) => x.id === id);
      if (!dv) return null;
      return add({ key: "dev:" + id, t: "dev", id, title: dv.name, hue: dv.hue, online: dv.online,
        sub: dv.kind === "hub" ? "The Gateway (this hub)" : dv.kind === "cloud" ? "Star (cloud storage)" : dv.remote ? "Remote computer" : "Planet (linked computer)",
        icon: dv.kind === "hub" ? ICONS.hub : dv.kind === "cloud" ? ICONS.cloud : ICONS.computer,
        ports: dv.shares.filter((f) => !f.drive).map((f) => ({ k: pkey(f.id, ""), share: f.id, path: "", label: f.name, ro: !writable(f.id) })) });
    };
    const driveNode = (id) => {
      const dr = (d.drives || []).find((x) => x.id === id);
      return add({ key: "drive:" + id, t: "drive", id, title: dr ? dr.name : "Drive", icon: ICONS.usb, online: !!(dr && dr.connected),
        sub: !dr ? "Cargo pod (not shared now)" : dr.connected ? `Cargo pod · in ${dr.dev_name || "a computer"}` : `Cargo pod · unplugged${dr.dev_name ? `, last in ${dr.dev_name}` : ""}`,
        ports: [{ k: pkey("@drive:" + id, ""), share: "@drive:" + id, path: "", label: "Whole drive", ro: dr ? !!dr.readonly : false }] });
    };
    const phoneNode = (id) => {
      const ph = (d.phones || []).find((x) => x.id === id);
      return add({ key: "phone:" + id, t: "phone", id, title: ph ? ph.name : "Phone", icon: ICONS.phone, online: true, sub: "Shuttle (phone)",
        ports: [{ k: "phone:" + id, phone: id, label: "Camera roll", ro: true, srcOnly: true }] });
    };
    const folderNode = (share, path) => {
      const dv = driveId(share) ? null : deviceOf(share);
      const parent = placeText(share, path.split("/").slice(0, -1).join("/"));
      return add({ key: "folder:" + pkey(share, path), t: "folder", share, path, title: lastSeg(path) || placeText(share, ""), icon: ICONS.folder,
        hue: dv ? dv.hue : 0, online: dv ? dv.online : true, sub: `${dv && dv.kind !== "hub" && !isRemote(share) ? "" : ""}in ${parent}`,
        ports: [{ k: pkey(share, path), share, path, label: lastSeg(path) || "This folder", ro: driveId(share) ? false : !writable(share) }] });
    };
    const nodeFor = (share, path) => {
      if (!path) {
        const vid = driveId(share);
        if (vid) return driveNode(vid);
        const dv = deviceOf(share);
        const n = dv && devNode(dv.id);
        if (n) {
          if (!n.ports.some((pt) => pt.k === pkey(share, ""))) n.ports.push({ k: pkey(share, ""), share, path: "", label: folderName(share), ro: !writable(share), missing: true });
          return n;
        }
      }
      return folderNode(share, path || "");
    };
    const pos = new Map();
    for (const s of d.map || []) {
      const n = s.t === "dev" ? devNode(s.id) : s.t === "drive" ? driveNode(s.id) : s.t === "phone" ? phoneNode(s.id) : s.t === "folder" ? folderNode(s.share, s.path) : null;
      if (n) pos.set(n.key, [s.x, s.y]);
    }
    // the wormholes
    const ps = d.pipelines || [], { back, skip } = pairsOf(ps), links = [];
    for (const p of ps) {
      if (skip.has(p.id)) continue;
      const bk = back.get(p.id) || null;
      const to = nodeFor(p.dest.share, p.dest.path);
      const srcs = p.trigger.type === "phone" ? [{ phone: p.trigger.dev }] : p.sources;
      srcs.forEach((s, i) => {
        const from = s.phone ? phoneNode(s.phone) : nodeFor(s.share, s.path);
        links.push({ id: p.id + (i ? ":" + i : ""), pid: p.id, p, back: bk, from: from.key, fromPort: s.phone ? "phone:" + s.phone : pkey(s.share, s.path),
          to: to.key, toPort: pkey(p.dest.share, p.dest.path), status: statusOf([p, bk]) });
      });
    }
    // an empty map starts with the Gateway and the computers that are on
    if (!nodes.size) devs.filter((x) => x.kind !== "cloud" && (x.kind === "hub" || x.online)).forEach((x) => devNode(x.id));
    for (const n of nodes.values()) {
      n.h = HEAD + n.ports.length * ROW + FOOT;
      const p = pos.get(n.key);
      if (p) { n.x = p[0]; n.y = p[1]; n.placed = true; }
      n.uses = links.filter((l) => l.from === n.key || l.to === n.key).length;
    }
    layout(nodes, links);
    return { nodes, links };
  }

  // Boxes without a saved place. Each group of connected boxes gets its own
  // band, left to right in the direction files flow (sources first), so a
  // line never has to cross a box it has nothing to do with. Boxes with no
  // wormholes yet sit in a row underneath. All of it below whatever the
  // owner already placed.
  const GAP_X = 540, GAP_Y = 40, BAND = 70;
  function layout(nodes, links) {
    const todo = [...nodes.values()].filter((n) => !n.placed);
    if (!todo.length) return;
    const placed = [...nodes.values()].filter((n) => n.placed);
    let top = placed.length ? Math.max(...placed.map((n) => n.y + n.h)) + BAND : 0;
    const left = placed.length ? Math.min(...placed.map((n) => n.x)) : 0;
    const keys = new Set(todo.map((n) => n.key));
    const edges = links.filter((l) => l.from !== l.to && keys.has(l.from) && keys.has(l.to));
    const root = new Map(todo.map((n) => [n.key, n.key]));
    const find = (k) => { while (root.get(k) !== k) k = root.get(k); return k; };
    for (const e of edges) root.set(find(e.from), find(e.to));
    const groups = new Map();
    for (const n of todo) { const r = find(n.key); if (!groups.has(r)) groups.set(r, []); groups.get(r).push(n); }
    const loners = [];
    for (const g of groups.values()) {
      if (g.length === 1 && !edges.some((e) => e.from === g[0].key || e.to === g[0].key)) { loners.push(g[0]); continue; }
      const layer = new Map(g.map((n) => [n.key, 0]));
      const ge = edges.filter((e) => layer.has(e.from));
      for (let i = 0; i < g.length; i++) {  // longest path, at most n rounds (so a loop can't spin)
        let moved = false;
        for (const e of ge) if (layer.get(e.to) < layer.get(e.from) + 1) { layer.set(e.to, layer.get(e.from) + 1); moved = true; }
        if (!moved) break;
      }
      const cols = [];
      for (const n of g) { const c = Math.min(layer.get(n.key), g.length); (cols[c] = cols[c] || []).push(n); }
      let h = 0;
      cols.forEach((col, c) => {
        if (!col) return;
        let y = top;
        for (const n of col) { n.x = left + c * GAP_X; n.y = y; y += n.h + GAP_Y; }
        h = Math.max(h, y - top);
      });
      top += h - GAP_Y + BAND;
    }
    loners.forEach((n, i) => { n.x = left + (i % 3) * GAP_X; n.y = top; if (i % 3 === 2 || i === loners.length - 1) top += Math.max(...loners.slice(i - (i % 3), i + 1).map((x) => x.h)) + GAP_Y; });
  }

  /* ---------------------------------------------------------------- geometry */

  function portXY(n, k, towards) {
    const i = Math.max(0, n.ports.findIndex((pt) => pt.k === k));
    const right = towards == null ? true : towards > n.x + W / 2;
    return { x: right ? n.x + W : n.x, y: n.y + HEAD + i * ROW + ROW / 2, dir: right ? 1 : -1 };
  }
  function curve(a, b) {
    const dx = Math.max(56, Math.min(240, Math.abs(b.x - a.x) * 0.5 + 40));
    const c1 = { x: a.x + a.dir * dx, y: a.y }, c2 = { x: b.x + b.dir * dx, y: b.y };
    const mid = { x: (a.x + 3 * c1.x + 3 * c2.x + b.x) / 8, y: (a.y + 3 * c1.y + 3 * c2.y + b.y) / 8 };
    return { d: `M${a.x},${a.y} C${c1.x},${c1.y} ${c2.x},${c2.y} ${b.x},${b.y}`, mid };
  }
  function linkGeom(l) {
    const A = M.nodes.get(l.from), B = M.nodes.get(l.to);
    if (!A || !B) return null;
    if (A === B) {  // a folder inside the same device: loop out to the right
      const a = portXY(A, l.fromPort, Infinity), b = portXY(B, l.toPort, Infinity);
      const dx = 70 + Math.abs(b.y - a.y) * 0.2;
      return { d: `M${a.x},${a.y} C${a.x + dx},${a.y} ${b.x + dx},${b.y} ${b.x},${b.y}`, mid: { x: a.x + dx * 0.75, y: (a.y + b.y) / 2 } };
    }
    const a = portXY(A, l.fromPort, B.x + W / 2), b = portXY(B, l.toPort, A.x + W / 2);
    return curve(a, b);
  }

  /* ---------------------------------------------------------------- view */

  function applyView() {
    const v = M.view;
    M.world.style.transform = `translate(${v.x}px, ${v.y}px) scale(${v.z})`;
    M.root.style.setProperty("--wm-z", v.z);
    M.root.querySelector("[data-wm-zoom]").textContent = `${Math.round(v.z * 100)}%`;
    clearTimeout(M.viewT);
    M.viewT = setTimeout(() => localSet("wmView", JSON.stringify(v)), 300);
  }
  function toWorld(cx, cy) {
    const r = M.view_el.getBoundingClientRect(), v = M.view;
    return { x: (cx - r.left - v.x) / v.z, y: (cy - r.top - v.y) / v.z };
  }
  function zoomAt(cx, cy, z) {
    const r = M.view_el.getBoundingClientRect(), v = M.view;
    z = Math.max(0.3, Math.min(2, z));
    const wx = (cx - r.left - v.x) / v.z, wy = (cy - r.top - v.y) / v.z;
    v.x = cx - r.left - wx * z; v.y = cy - r.top - wy * z; v.z = z;
    applyView();
  }
  function fit() {
    const ns = [...M.nodes.values()];
    const r = M.view_el.getBoundingClientRect();
    if (!ns.length || !r.width) return;
    const x0 = Math.min(...ns.map((n) => n.x)) - 60, y0 = Math.min(...ns.map((n) => n.y)) - 60;
    const x1 = Math.max(...ns.map((n) => n.x + W)) + 60, y1 = Math.max(...ns.map((n) => n.y + n.h)) + 60;
    const z = Math.max(0.3, Math.min(1, r.width / (x1 - x0), r.height / (y1 - y0)));
    M.view = { x: (r.width - (x1 - x0) * z) / 2 - x0 * z, y: (r.height - (y1 - y0) * z) / 2 - y0 * z, z };
    applyView();
  }

  /* ---------------------------------------------------------------- drawing */

  function nodeHTML(n) {
    const sel = M.sel && M.sel.type === "node" && M.sel.key === n.key;
    return `<div class="wm-node t-${n.t}${n.online ? "" : " offline"}${sel ? " sel" : ""} hue-${n.hue || 0}" data-node="${esc(n.key)}" tabindex="0" role="group"
      aria-label="${esc(`${n.title}, ${n.sub}`)}">
      <div class="wm-nh" data-drag-node><span class="wm-ni">${n.icon}</span><span class="wm-nt"><b>${esc(n.title)}</b><small>${esc(n.sub)}</small></span>
        <span class="wm-on" data-tip="${n.online ? "Connected" : "Not connected right now"}"></span></div>
      <div class="wm-ports">${n.ports.map((pt) => `<div class="wm-port${pt.ro ? " ro" : ""}${pt.missing ? " missing" : ""}" data-port="${esc(pt.k)}">
        <i class="wm-pd l"></i><span class="wm-pl">${esc(pt.label)}</span>${pt.srcOnly ? `<span class="wm-pt">sends</span>` : pt.ro ? `<span class="wm-pt" data-tip="Read only: files can come from here, not go to it">${ICONS.lock}</span>` : ""}<i class="wm-pd r"></i></div>`).join("")}</div></div>`;
  }
  function placeNode(el, n) { el.style.transform = `translate(${n.x}px, ${n.y}px)`; }

  function drawNodes() {
    M.nodesEl.innerHTML = [...M.nodes.values()].map(nodeHTML).join("");
    for (const el of M.nodesEl.children) placeNode(el, M.nodes.get(el.dataset.node));
    markPorts();
  }
  function markPorts() {
    const used = new Set();
    for (const l of M.links) { used.add(l.from + "|" + l.fromPort); used.add(l.to + "|" + l.toPort); }
    M.nodesEl.querySelectorAll(".wm-port").forEach((el) => el.classList.toggle("used", used.has(el.closest("[data-node]").dataset.node + "|" + el.dataset.port)));
  }

  function svgEl(tag, attrs) {
    const e = document.createElementNS(M.paths.namespaceURI, tag);  // the SVG namespace, from the <svg> the page already made
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }
  function drawLinks() {
    const g = M.paths, labels = [];
    g.textContent = "";
    const selId = M.sel && M.sel.type === "link" ? M.sel.pid : null;
    for (const l of M.links) {
      const geo = linkGeom(l);
      if (!l || !geo) continue;
      l.mid = geo.mid;
      const sel = selId === l.pid;
      const grp = svgEl("g", { class: `wm-link s-${l.status}${sel ? " sel" : ""}${l.back ? " both" : ""}`, "data-link": l.pid });
      grp.appendChild(svgEl("path", { d: geo.d, class: "wm-glow" }));
      const core = svgEl("path", { d: geo.d, class: "wm-core", id: "wmP-" + l.id.replace(/:/g, "-"), "marker-end": `url(#wmA-${l.status})` });
      if (l.back) core.setAttribute("marker-start", `url(#wmA-${l.status})`);
      grp.appendChild(core);
      grp.appendChild(svgEl("path", { d: geo.d, class: "wm-hit" }));
      if (l.status === "run" && !reduced()) {
        const backRuns = l.back && l.back.running && !(l.p.running);
        for (const delay of [0, 0.8]) {
          const dot = svgEl("circle", { r: 4.5, class: "wm-cargo" });
          const am = svgEl("animateMotion", { dur: "1.6s", repeatCount: "indefinite", begin: `${delay}s`, ...(backRuns ? { keyPoints: "1;0", keyTimes: "0;1", calcMode: "linear" } : {}) });
          am.appendChild(svgEl("mpath", { href: "#" + core.id }));
          dot.appendChild(am);
          grp.appendChild(dot);
        }
      }
      g.appendChild(grp);
      if (!l.id.includes(":")) labels.push(l);
    }
    M.labelsEl.innerHTML = labels.map((l) => {
      const t = l.p.trigger.type, run = l.p.running || (l.back && l.back.running);
      const extra = l.status === "run" && run ? ` ${run.bytes_total ? Math.min(99, Math.floor(run.bytes_done / run.bytes_total * 100)) : 0}%` : "";
      return `<button class="wm-label s-${l.status}${selId === l.pid ? " sel" : ""}" data-link="${esc(l.pid)}" aria-label="${esc(`${l.p.name}: ${l.back ? "both ways" : "one way"}, ${TRIG_WORD[t]}, ${STATUS_WORD[l.status]}`)}">
        ${ICONS[TRIG_ICON[t]] || ICONS.flow}<span class="wm-ln">${esc(l.p.name)}</span>${l.back ? `<span class="wm-both" aria-hidden="true">⇄</span>` : ""}
        ${l.status !== "ok" ? `<span class="wm-st">${STATUS_WORD[l.status]}${extra}</span>` : ""}</button>`;
    }).join("");
    for (const el of M.labelsEl.children) {
      const l = M.links.find((x) => x.pid === el.dataset.link && x.mid);
      if (l) el.style.transform = `translate(${l.mid.x}px, ${l.mid.y}px) translate(-50%, -50%)`;
    }
  }
  function redraw() { drawNodes(); drawLinks(); }

  /* ---------------------------------------------------------------- saving the map */

  function saveMap() {
    if (!M.data.can_edit) return;
    clearTimeout(M.saveT);
    M.saveT = setTimeout(() => {
      const nodes = [...M.nodes.values()].map((n) => ({ t: n.t, ...(n.t === "folder" ? { share: n.share, path: n.path } : { id: n.id }), x: Math.round(n.x), y: Math.round(n.y) }))
        .filter((n) => n.t !== "folder" || n.path);
      M.data.map = nodes;
      postJSON("/api/pipelines/map", { nodes }).catch((err) => toast(err.message || "Couldn't save the map", { type: "error" }));
    }, 500);
  }
  function addNode(spec, at) {
    const key = spec.t === "folder" ? "folder:" + pkey(spec.share, spec.path) : `${spec.t}:${spec.id}`;
    if (!M.nodes.has(key)) {
      const c = at || toWorld(M.view_el.getBoundingClientRect().left + M.view_el.clientWidth / 2, M.view_el.getBoundingClientRect().top + M.view_el.clientHeight / 2);
      M.data.map = (M.data.map || []).concat([{ ...spec, x: Math.round(c.x - W / 2), y: Math.round(c.y - 30) }]);
      rebuild();
      const n = M.nodes.get(key);
      if (n) { Object.assign(n, freeSpot(n)); redraw(); }
      saveMap();
    }
    select({ type: "node", key });
    const el = M.nodesEl.querySelector(`[data-node="${CSS.escape(key)}"]`);
    if (el) el.focus({ preventScroll: true });
  }
  // The nearest place to n where it doesn't cover another box.
  function freeSpot(n) {
    const others = [...M.nodes.values()].filter((o) => o !== n);
    const hits = (x, y) => others.some((o) => x < o.x + W + 24 && x + W + 24 > o.x && y < o.y + o.h + 24 && y + n.h + 24 > o.y);
    for (let r = 0; r < 40; r++) {
      for (const [dx, dy] of [[0, r], [0, -r], [r, 0], [-r, 0], [r, r], [-r, r]]) {
        const x = n.x + dx * 30, y = n.y + dy * 30;
        if (!hits(x, y)) return { x, y };
      }
    }
    return { x: n.x, y: n.y };
  }
  function specFor(share, path) {
    path = String(path || "").replace(/^\/+|\/+$/g, "");
    if (!path) {
      const vid = driveId(share);
      if (vid) return { t: "drive", id: vid };
      const dv = deviceOf(share);
      if (dv && dv.shares.some((f) => f.id === share && !f.drive)) return { t: "dev", id: dv.id };
      const ds = dv && dv.shares.find((f) => f.id === share && f.drive);
      if (ds && dv.kind === "hub") {  // a drive's own folder on the hub: use the drive, wherever it goes next
        const dr = ((M && M.data.drives) || []).find((x) => x.name === share);
        if (dr) return { t: "drive", id: dr.id };
      }
    }
    return { t: "folder", share, path };
  }

  /* ---------------------------------------------------------------- side panel */

  function partner(p) { const ps = M.data.pipelines || []; const o = p.pair && ps.find((x) => x.id === p.pair); return o && o.pair === p.id ? o : null; }

  function statusHTML(p) {
    const bk = M.links.find((l) => l.pid === p.id)?.back || null;
    const halves = [p, bk].filter(Boolean);
    const st = statusOf(halves);
    const edit = M.data.can_edit;
    const review = halves.filter((x) => x.needs_review);
    const reports = halves.filter((x) => x.needs_review && x.dry_report);
    const canRun = p.trigger.type !== "phone";
    return `<div class="wm-stat s-${st}"><span class="wm-stdot"></span><b>${STATUS_WORD[st]}</b>
        ${p.running ? `<small class="num">${p.running.files_done.toLocaleString()} of ${p.running.files_total.toLocaleString()} files · ${fmtSize(p.running.bytes_done)} of ${fmtSize(p.running.bytes_total)}</small>` : ""}</div>
      <p class="wm-when">${plWhen(p)}${p.next && p.enabled ? ` · next ${fmtWhen(p.next)}` : ""}</p>
      <p class="muted">${esc(plWhat(p))}${bk ? ". The same each way; a file whose name is already on the other side is skipped" : ""}.</p>
      ${halves.map((x) => `<p class="wm-last"><small>${bk ? `<b>${x === p ? "There" : "Back"}:</b> ` : ""}${esc(plLast(x))}</small></p>`).join("")}
      ${p.paused ? `<p class="off-review bad">${ICONS.bad}<span>Paused itself: ${esc(p.paused.why)}. Check the run report under the map, fix the cause, then turn it back on.</span></p>` : ""}
      ${review.length ? `<p class="off-review">${ICONS.note}<span>${reports.length ? `Dry run done: ${reports.map((x) => `it would ${x.action} <b class="num">${x.dry_report.files.toLocaleString()}</b> file${x.dry_report.files === 1 ? "" : "s"}${bk ? ` ${x === p ? "there" : "back"}` : ""}`).join(", ")}. Check the list, then approve it.`
        : p.trigger.type === "phone" ? "The phone does a dry run the next time it's home on Wi-Fi. Then check the list here and approve it." : "New or changed: its first run is a dry run that copies nothing. Run it, check the list, then approve it."}</span></p>` : ""}
      ${edit ? `<div class="wm-acts">
        ${reports.length ? `<button class="btn small" data-pl-see="${esc(reports[0].id)}"${reports.length > 1 ? ` data-pl-both="1"` : ""}>${ICONS.info}See the list</button><button class="btn small primary" data-pl-ack="${esc(reports[0].id)}"${reports.length > 1 ? ` data-pl-both="1"` : ""}>${ICONS.ok}Looks right</button>` : ""}
        ${canRun && !(reports.length === halves.length) ? `<button class="btn small${review.length ? "" : " primary"}" data-pl-run="${esc(p.id)}"${bk ? ` data-pl-both="1"` : ""}${p.running ? " disabled" : ""}>${ICONS.plane}${review.length ? "Dry run" : "Run now"}</button>` : ""}
        <button class="btn small ghost" data-wm-onoff="${p.enabled ? "0" : "1"}">${p.enabled ? "Turn off" : "Turn on"}</button></div>` : ""}`;
  }

  function panelLink(pid) {
    const p = (M.data.pipelines || []).find((x) => x.id === pid);
    if (!p) return panelEmpty();
    const bk = partner(p);
    M.panel.innerHTML = `<div class="wm-ph"><span class="wm-ni">${ICONS.flow}</span><div><h2>${esc(p.name)}</h2><small>${bk ? "Two-way wormhole" : "Wormhole"}: ${esc(p.from_label || "Phone camera")} ${bk ? "⇄" : "→"} ${esc(p.to_label)}</small></div>
      <button class="icon-btn" data-wm-close aria-label="Close">${ICONS.x}</button></div>
      <div id="wmStat">${statusHTML(p)}</div>
      ${M.data.can_edit ? `<div class="wm-form" id="wmForm"></div>` : `<p class="hint">${ICONS.lock}This device can look at wormholes but not change them.</p>`}`;
    if (M.data.can_edit) editPipeline(p, false, { host: M.panel.querySelector("#wmForm"), both: !!bk, onDone: refresh, onCancel: () => select(null) });
  }
  function panelNew(from, to) {
    const fp = portOf(from), tp = portOf(to);
    const phone = fp.phone, drive = driveId(fp.share) || driveId(tp.share);
    const trigger = phone ? { type: "phone", dev: phone } : drive ? { type: "drive", drive } : { type: "folder", share: fp.share, path: fp.path, settle: 30 };
    const name = phone ? "Phone photos come home" : `${lastSeg(fp.path) || folderName(fp.share)} to ${lastSeg(tp.path) || (driveId(tp.share) ? placeText(tp.share, "") : folderName(tp.share))}`;
    const p = { name, trigger, sources: phone ? [] : [{ share: fp.share, path: fp.path }], dest: { share: tp.share, path: tp.path }, action: "copy", only_new: true,
      layout: phone ? "date" : "keep", conflict: phone ? "skip" : "keep_both", cooldown_min: phone || drive ? 60 : 0 };
    M.panel.innerHTML = `<div class="wm-ph"><span class="wm-ni">${ICONS.plusCircle}</span><div><h2>New wormhole</h2><small>${esc(phone ? "Camera roll" : placeText(fp.share, fp.path))} → ${esc(placeText(tp.share, tp.path))}</small></div>
      <button class="icon-btn" data-wm-close aria-label="Close">${ICONS.x}</button></div>
      <div class="wm-form" id="wmForm"></div>`;
    editPipeline(p, true, { host: M.panel.querySelector("#wmForm"), both: false, canBoth: !phone && !fp.ro && !tp.ro,
      onDone: (out) => { M.sel = out && out.pipeline ? { type: "link", pid: out.pipeline.id } : null; refresh(); },
      onCancel: () => select(null) });
  }
  function panelNode(key) {
    const n = M.nodes.get(key);
    if (!n) return panelEmpty();
    const ls = M.links.filter((l) => l.from === key || l.to === key);
    const seen = new Set();
    const rows = ls.filter((l) => !seen.has(l.pid) && seen.add(l.pid)).map((l) => {
      const out = l.from === key;
      return `<button class="row wm-lrow s-${l.status}" data-link="${esc(l.pid)}"><span class="wm-stdot"></span><span class="nm"><b>${esc(l.p.name)}</b><small class="meta">${l.back ? "⇄ both ways with" : out ? "→ to" : "← from"} ${esc(out ? l.p.to_label : (l.p.from_label || "Phone camera"))}</small></span></button>`;
    }).join("");
    const open = n.t === "folder" ? { share: n.share, path: n.path } : n.t === "drive" ? { share: (((M.data.drives || []).find((d) => d.id === n.id) || {}).connected ? n.ports[0].share : null) } : n.ports[0] && !n.ports[0].phone ? { share: n.ports[0].share, path: "" } : null;
    M.panel.innerHTML = `<div class="wm-ph"><span class="wm-ni">${n.icon}</span><div><h2>${esc(n.title)}</h2><small>${esc(n.sub)}</small></div>
      <button class="icon-btn" data-wm-close aria-label="Close">${ICONS.x}</button></div>
      <p class="muted">${n.t === "phone" ? "The phone sends its new photos and videos itself when it's home on Wi-Fi." : "Drag from a folder's row to another box to make a wormhole."}</p>
      ${rows ? `<h3 class="wm-h3">Wormholes</h3><div class="rows">${rows}</div>` : `<p class="muted">No wormholes yet.</p>`}
      <div class="wm-acts">
        ${M.data.can_edit && n.ports.length ? `<button class="btn small primary" data-wm-from="${esc(n.ports[0].k)}">${ICONS.plusCircle}New wormhole from here</button>` : ""}
        ${open && open.share && !driveId(open.share) ? `<button class="btn small" data-wm-open="${esc(open.share)}" data-path="${esc(open.path || "")}">${ICONS.open}Open</button>` : ""}
        ${M.data.can_edit ? `<button class="btn small ghost" data-wm-remove${n.uses ? ` disabled data-tip="Used by ${n.uses} wormhole${n.uses === 1 ? "" : "s"}: delete those first"` : ""}>${ICONS.x}Remove from the map</button>` : ""}</div>`;
  }
  function panelEmpty() {
    const ps = M.data.pipelines || [];
    M.panel.innerHTML = `<div class="wm-ph"><span class="wm-ni">${ICONS.flow}</span><div><h2>${esc(N("pipelines"))}</h2><small>${ps.length ? `${M.links.filter((l) => !l.id.includes(":")).length} on the map` : "None yet"}</small></div></div>
      <ol class="wm-how">
        <li><b>Add boxes</b> from the left: devices, drives, your phone, or one folder. You can also drag a folder from the sidebar or a tab onto the map.</li>
        <li><b>Drag from a folder's row</b> to a row in another box. That makes a wormhole from the first to the second.</li>
        <li><b>Click a line</b> to choose when it runs, which files, copy or move, and one way or both ways.</li></ol>
      <div class="wm-legend"><span class="s-ok"><i></i>Ready</span><span class="s-run"><i></i>Moving files now</span><span class="s-review"><i></i>Needs a look</span><span class="s-fail"><i></i>Failed</span><span class="s-off"><i></i>Off</span></div>
      <p class="hint">${ICONS.shield}Every new or changed wormhole does a dry run first and only runs for real once you approve it with your PIN.</p>`;
  }
  function portOf(ref) {
    const n = M.nodes.get(ref.node);
    return (n && n.ports.find((pt) => pt.k === ref.port)) || {};
  }
  function select(sel) {
    if (M.temp && (!sel || sel.type !== "new")) { M.temp = null; M.tempEl.setAttribute("d", ""); }
    M.sel = sel;
    M.root.classList.toggle("has-sel", !!sel);
    if (!sel) panelEmpty();
    else if (sel.type === "link") panelLink(sel.pid);
    else if (sel.type === "node") panelNode(sel.key);
    else if (sel.type === "new") panelNew(sel.from, sel.to);
    M.nodesEl.querySelectorAll(".wm-node").forEach((el) => el.classList.toggle("sel", !!sel && sel.type === "node" && sel.key === el.dataset.node));
    drawLinks();
  }

  /* ---------------------------------------------------------------- connecting */

  function canDrop(from, to) {
    if (!to || !to.port) return "";
    if (from.node === to.node && from.port === to.port) return "";
    const a = portOf(from), b = portOf(to);
    if (b.srcOnly) return "A phone's camera roll can only send";
    if (b.ro) return "That folder is read only";
    if (!a.phone && a.share === b.share && (b.path + "/").startsWith(a.path ? a.path + "/" : "")) return "It can't go into a folder it takes files from";
    return "ok";
  }
  function portAt(cx, cy) {
    const el = document.elementFromPoint(cx, cy);
    const port = el && el.closest && el.closest(".wm-port");
    if (!port || !M.root.contains(port)) return null;
    return { node: port.closest("[data-node]").dataset.node, port: port.dataset.port, el: port };
  }
  function drawTemp(from, cx, cy, target) {
    const A = M.nodes.get(from.node), w = toWorld(cx, cy);
    let b = { x: w.x, y: w.y, dir: w.x > A.x + W / 2 ? -1 : 1 };
    if (target) {
      const B = M.nodes.get(target.node);
      b = portXY(B, target.port, A.x + W / 2);
    }
    const a = portXY(A, from.port, b.x);
    M.tempEl.setAttribute("d", curve(a, b).d);
  }

  /* ---------------------------------------------------------------- pointer */

  function onDown(e) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    const t = e.target;
    if (t.closest(".wm-label, .wm-tools, .wm-pal, .wm-panel")) return;
    const hit = t.closest(".wm-hit");
    if (hit) return;  // click selects the line
    const nodeEl = t.closest(".wm-node");
    const edit = M.data.can_edit;
    const port = t.closest(".wm-port");
    if (port && edit) {
      const from = { node: nodeEl.dataset.node, port: port.dataset.port };
      M.drag = { kind: "link", from, sx: e.clientX, sy: e.clientY, moved: false };
    } else if (nodeEl) {
      const n = M.nodes.get(nodeEl.dataset.node);
      M.drag = { kind: "node", n, el: nodeEl, sx: e.clientX, sy: e.clientY, ox: n.x, oy: n.y, moved: false };
      M.nodesEl.querySelectorAll(".lift").forEach((x) => x.classList.remove("lift"));
      nodeEl.classList.add("lift");
    } else {
      M.drag = { kind: "pan", sx: e.clientX, sy: e.clientY, ox: M.view.x, oy: M.view.y, moved: false };
    }
    M.view_el.setPointerCapture(e.pointerId);
  }
  function onMove(e) {
    const d = M.drag;
    if (!d) return;
    const dx = e.clientX - d.sx, dy = e.clientY - d.sy;
    if (!d.moved && Math.hypot(dx, dy) < 4) return;
    d.moved = true;
    M.root.classList.add("dragging");
    if (d.kind === "pan") { M.view.x = d.ox + dx; M.view.y = d.oy + dy; applyView(); }
    else if (d.kind === "node") {
      if (!M.data.can_edit) return;
      d.n.x = Math.round(d.ox + dx / M.view.z); d.n.y = Math.round(d.oy + dy / M.view.z);
      placeNode(d.el, d.n); drawLinks();
    } else if (d.kind === "link") {
      const target = portAt(e.clientX, e.clientY);
      const ok = target ? canDrop(d.from, target) : "";
      M.nodesEl.querySelectorAll(".wm-port.drop-ok, .wm-port.drop-no").forEach((x) => x.classList.remove("drop-ok", "drop-no"));
      if (target && ok) target.el.classList.add(ok === "ok" ? "drop-ok" : "drop-no");
      d.target = ok === "ok" ? target : null;
      d.why = ok && ok !== "ok" ? ok : "";
      M.tempEl.classList.toggle("bad", !!d.why);
      drawTemp(d.from, e.clientX, e.clientY, d.target);
      const hint = M.root.querySelector(".wm-hint");
      hint.textContent = d.why || (d.target ? "Let go to make a wormhole" : "Drop on a folder's row");
      hint.hidden = false;
      hint.style.transform = `translate(${e.clientX - M.view_el.getBoundingClientRect().left + 14}px, ${e.clientY - M.view_el.getBoundingClientRect().top + 16}px)`;
    }
  }
  function onUp(e) {
    const d = M.drag;
    M.drag = null;
    M.root.classList.remove("dragging");
    M.root.querySelector(".wm-hint").hidden = true;
    M.nodesEl.querySelectorAll(".wm-port.drop-ok, .wm-port.drop-no").forEach((x) => x.classList.remove("drop-ok", "drop-no"));
    if (!d) return;
    if (d.kind === "pan" && !d.moved) return select(null);
    if (d.kind === "node") {
      if (!d.moved) return select({ type: "node", key: d.n.key });
      if (M.data.can_edit) { d.n.placed = true; saveMap(); }
      return;
    }
    if (d.kind === "link") {
      if (!d.moved) return select({ type: "node", key: d.from.node });
      if (!d.target) { M.tempEl.setAttribute("d", ""); if (d.why) toast(d.why); return; }
      const dup = M.links.find((l) => (l.from === d.from.node && l.fromPort === d.from.port && l.to === d.target.node && l.toPort === d.target.port)
        || (l.back && l.to === d.from.node && l.toPort === d.from.port && l.from === d.target.node && l.fromPort === d.target.port));
      if (dup) { M.tempEl.setAttribute("d", ""); toast("There's already a wormhole there", { type: "info" }); return select({ type: "link", pid: dup.pid }); }
      M.temp = { from: d.from, to: d.target };
      select({ type: "new", from: d.from, to: d.target });
      M.temp = { from: d.from, to: d.target };
      drawTemp(d.from, 0, 0, d.target);
    }
  }
  function onWheel(e) {
    e.preventDefault();
    if (e.ctrlKey || Math.abs(e.deltaY) >= Math.abs(e.deltaX)) zoomAt(e.clientX, e.clientY, M.view.z * Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)));
    else { M.view.x -= e.deltaX; applyView(); }
  }
  function onClick(e) {
    const close = e.target.closest("[data-wm-close]");
    if (close) return select(null);
    const lk = e.target.closest("[data-link]");
    if (lk && M.root.contains(lk) && !e.target.closest("[data-pl-run],[data-pl-ack],[data-pl-see]")) return select({ type: "link", pid: lk.dataset.link });
    const tool = e.target.closest("[data-wm-tool]");
    if (tool) {
      const r = M.view_el.getBoundingClientRect();
      const k = tool.dataset.wmTool;
      if (k === "in" || k === "out") zoomAt(r.left + r.width / 2, r.top + r.height / 2, M.view.z * (k === "in" ? 1.2 : 1 / 1.2));
      if (k === "fit") fit();
      if (k === "tidy") return tidy();
      return;
    }
    const add = e.target.closest("[data-wm-add]");
    if (add) { if (innerWidth < 1024) M.root.classList.add("pal-off"); return addNode(JSON.parse(add.dataset.wmAdd)); }
    if (e.target.closest("[data-wm-folder]")) {
      return pickFolder("Add a folder to the map", (to) => addNode(specFor(to.share, to.path)), "Add this folder", { any: true });
    }
    const from = e.target.closest("[data-wm-from]");
    if (from && M.sel && M.sel.type === "node") {
      const fp = portOf({ node: M.sel.key, port: from.dataset.wmFrom });
      const p = fp.phone ? { name: "Phone photos come home", trigger: { type: "phone", dev: fp.phone }, sources: [], dest: { share: "", path: "" }, layout: "date", conflict: "skip" }
        : { name: "", trigger: { type: "folder", share: fp.share, path: fp.path, settle: 30 }, sources: [{ share: fp.share, path: fp.path }], dest: { share: "", path: "" } };
      M.panel.innerHTML = `<div class="wm-ph"><span class="wm-ni">${ICONS.plusCircle}</span><div><h2>New wormhole</h2><small>From ${esc(fp.phone ? "the camera roll" : placeText(fp.share, fp.path))}</small></div>
        <button class="icon-btn" data-wm-close aria-label="Close">${ICONS.x}</button></div><div class="wm-form" id="wmForm"></div>`;
      editPipeline(p, true, { host: M.panel.querySelector("#wmForm"), canBoth: !fp.phone && !fp.ro, onDone: (out) => { M.sel = out && out.pipeline ? { type: "link", pid: out.pipeline.id } : null; refresh(); }, onCancel: () => select(null) });
      return;
    }
    const open = e.target.closest("[data-wm-open]");
    if (open) return go(open.dataset.wmOpen, open.dataset.path || "");
    if (e.target.closest("[data-wm-remove]") && M.sel && M.sel.type === "node") {
      const n = M.nodes.get(M.sel.key);
      if (!n || n.uses) return;
      M.nodes.delete(n.key);
      M.data.map = (M.data.map || []).filter((s) => (s.t === "folder" ? "folder:" + pkey(s.share, s.path) : `${s.t}:${s.id}`) !== n.key);
      saveMap();
      select(null); drawNodes();
      return;
    }
    const onoff = e.target.closest("[data-wm-onoff]");
    if (onoff && M.sel && M.sel.type === "link") {
      const p = (M.data.pipelines || []).find((x) => x.id === M.sel.pid);
      const on = onoff.dataset.wmOnoff === "1";
      onoff.disabled = true;
      Promise.all([p, partner(p)].filter(Boolean).map((x) => postJSON("/api/pipelines/enable", { id: x.id, enabled: on })))
        .then(() => { toast(on ? "Turned on" : "Turned off", { type: "success" }); refresh(); })
        .catch((err) => { toast(err.message, { type: "error" }); onoff.disabled = false; });
    }
  }
  function onKey(e) {
    if (e.key === "Escape" && (M.sel || M.drag)) {
      if (e.target.closest && e.target.closest("input, select, textarea")) return;
      M.drag = null; M.tempEl.setAttribute("d", ""); select(null); return;
    }
    const el = e.target.closest && e.target.closest(".wm-node");
    if (!el || e.target !== el) return;
    const n = M.nodes.get(el.dataset.node);
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select({ type: "node", key: n.key }); return; }
    const step = e.shiftKey ? 60 : 20;
    const mv = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (mv && M.data.can_edit) {
      e.preventDefault();
      n.x += mv[0]; n.y += mv[1]; n.placed = true;
      placeNode(el, n); drawLinks(); saveMap();
    }
    if ((e.key === "Delete" || e.key === "Backspace") && M.data.can_edit) {
      e.preventDefault();
      select({ type: "node", key: n.key });
      if (n.uses) toast(`Used by ${n.uses} wormhole${n.uses === 1 ? "" : "s"}: delete those first`);
      else M.root.querySelector("[data-wm-remove]").click();
    }
  }

  // Folders dragged in from the sidebar, a folder tab, or the palette.
  function onDragOver(e) {
    const ty = e.dataTransfer.types;
    if (!M.data.can_edit || !(ty.includes(DND_WM) || ty.includes(TAB_DND))) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
    M.view_el.classList.add("drop-on");
  }
  function onDrop(e) {
    M.view_el.classList.remove("drop-on");
    if (!M.data.can_edit) return;
    let spec = null;
    try {
      if (e.dataTransfer.types.includes(DND_WM)) spec = JSON.parse(e.dataTransfer.getData(DND_WM));
      else if (e.dataTransfer.types.includes(TAB_DND)) {
        const t = tabs.list.find((x) => String(x.id) === e.dataTransfer.getData(TAB_DND));
        if (t && t.share && !t.page && t.share !== "@pc" && t.share !== "@inbox") spec = specFor(t.share, t.path);
        else if (t) { toast("Only a folder tab can go on the map"); return; }
      }
    } catch { spec = null; }
    if (!spec) return;
    e.preventDefault();
    e.stopPropagation();
    if (spec.share != null) spec = specFor(spec.share, spec.path);
    const w = toWorld(e.clientX, e.clientY);
    addNode(spec, { x: w.x, y: w.y + 20 });
  }
  function onDragStart(e) {
    if (!M) return;
    const pi = e.target.closest && e.target.closest("[data-wm-add]");
    if (pi && M.root.contains(pi)) { e.dataTransfer.setData(DND_WM, pi.dataset.wmAdd); e.dataTransfer.effectAllowed = "copy"; return; }
    const a = e.target.closest && e.target.closest('#side a[data-go="folder"][data-share]');
    if (a && a.dataset.share !== "@pc" && a.dataset.share !== "@inbox") {
      e.dataTransfer.setData(DND_WM, JSON.stringify({ share: a.dataset.share, path: a.dataset.path || "" }));
      e.dataTransfer.effectAllowed = "copy";
    }
  }
  function onDragLeave(e) { if (!M.view_el.contains(e.relatedTarget)) M.view_el.classList.remove("drop-on"); }

  /* ---------------------------------------------------------------- palette */

  function paletteHTML() {
    const d = M.data, devs = devices(), on = (key) => M.nodes.has(key);
    const item = (spec, key, icon, name, sub) => `<button class="wm-pi${on(key) ? " on" : ""}" draggable="${d.can_edit}" data-wm-add='${esc(JSON.stringify(spec))}'${d.can_edit ? "" : " disabled"}
        aria-label="${esc(`${on(key) ? "Show" : "Add"} ${name}`)}"><span class="wm-ni">${icon}</span><span class="wm-nt"><b>${esc(name)}</b><small>${esc(on(key) ? "On the map" : sub)}</small></span>${on(key) ? ICONS.check : ICONS.plus}</button>`;
    const sec = (title, html) => html ? `<div class="wm-psec"><h3 class="wm-h3">${esc(title)}</h3>${html}</div>` : "";
    const planets = devs.filter((x) => x.kind !== "cloud").map((x) => item({ t: "dev", id: x.id }, "dev:" + x.id, x.kind === "hub" ? ICONS.hub : ICONS.computer, x.name, x.kind === "hub" ? "The Gateway" : x.online ? "Online" : "Offline")).join("");
    const stars = devs.filter((x) => x.kind === "cloud").map((x) => item({ t: "dev", id: x.id }, "dev:" + x.id, ICONS.cloud, x.name, "Cloud storage")).join("");
    const pods = (d.drives || []).map((x) => item({ t: "drive", id: x.id }, "drive:" + x.id, ICONS.usb, x.name, x.connected ? `In ${x.dev_name || "a computer"}` : "Unplugged")).join("");
    const phones = (d.phones || []).map((x) => item({ t: "phone", id: x.id }, "phone:" + x.id, ICONS.phone, x.name, "Camera roll")).join("");
    return `<div class="wm-ph"><span class="wm-ni">${ICONS.plusCircle}</span><div><h2>Add to the map</h2><small>Click, or drag onto the map</small></div>
        <button class="icon-btn wm-palx" data-wm-pal aria-label="Hide this panel">${ICONS.sidebar}</button></div>
      <div class="wm-pscroll">
      ${sec("Gateway and planets", planets)}${sec("Stars", stars)}${sec("Cargo pods", pods || `<p class="muted wm-pnote">Approve a drive under Cargo hold to use it here.</p>`)}${sec("Shuttles", phones)}
      <div class="wm-psec"><h3 class="wm-h3">One folder</h3><button class="btn small wm-pfold" data-wm-folder${d.can_edit ? "" : " disabled"}>${ICONS.folderPlus}Pick a folder…</button>
        <p class="muted wm-pnote">Or drag a folder from the sidebar, or a folder tab, onto the map.</p></div>
      ${d.can_edit && (d.templates || []).length ? `<div class="wm-psec"><h3 class="wm-h3">Start from a template</h3>${d.templates.map((t) => `<button class="pl-tpl" data-pl-tpl="${esc(t.key)}"><b>${esc(t.title)}</b><small>${esc(t.text)}</small></button>`).join("")}</div>` : ""}
      </div>`;
  }

  /* ---------------------------------------------------------------- lifecycle */

  function rebuild() {
    const m = build(M.data);
    // keep boxes where they are on screen while the data refreshes
    for (const [k, n] of m.nodes) { const o = M.nodes && M.nodes.get(k); if (o && !n.placed) { n.x = o.x; n.y = o.y; } }
    M.nodes = m.nodes; M.links = m.links;
    redraw();
    M.pal.innerHTML = paletteHTML();
  }
  function tidy() {
    if (!M.data.can_edit) return;
    for (const n of M.nodes.values()) n.placed = false;
    layout(M.nodes, M.links);
    redraw(); fit(); saveMap();
  }
  async function refresh() {
    if (!M) return;
    try {
      const d = await api("/api/pipelines");
      if (!M || parseHash().page !== "pipelines") return;
      state.pipelines = d;
      update(d);
    } catch { /* the next tick tries again */ }
  }
  function schedule() {
    clearTimeout(M.timer);
    const busy = (M.data.pipelines || []).some((p) => p.running || p.waiting);
    M.timer = setTimeout(async () => {
      if (!M || !document.body.contains(M.root)) return unmount();
      if (!document.hidden) await refresh();
      if (M) schedule();
    }, busy ? 2500 : 10000);
  }
  function update(d) {
    if (!M) return;
    M.data = d;
    rebuild();
    if (M.sel && M.sel.type === "link") {
      const p = (d.pipelines || []).find((x) => x.id === M.sel.pid);
      if (!p) select(null);
      else {
        const st = M.panel.querySelector("#wmStat");
        if (st && M.panel.querySelector("#wmForm") && M.panel.querySelector("#wmForm").childElementCount) st.innerHTML = statusHTML(p);
        else panelLink(p.id);
      }
    } else if (M.sel && M.sel.type === "node") { if (M.nodes.has(M.sel.key)) panelNode(M.sel.key); else select(null); }
    else if (!M.sel) panelEmpty();
    schedule();
  }
  function unmount() {
    if (!M) return;
    clearTimeout(M.timer); clearTimeout(M.saveT);
    document.removeEventListener("keydown", onKey);
    M = null;
  }
  function mount(host, d) {
    unmount();
    const narrow = innerWidth < 1024;  // there the add panel covers the map, so it starts closed
    host.innerHTML = `<div class="wm${narrow || localGet("wmPal") === "0" ? " pal-off" : ""}">
      <aside class="wm-pal glass-panel" aria-label="Add to the map"></aside>
      <div class="wm-view" tabindex="-1" aria-label="Wormhole map. Boxes are folders and devices; lines are wormholes.">
        <div class="wm-world">
          <svg class="wm-svg" width="1" height="1" aria-hidden="true"><defs>
            ${Object.keys(STATUS_WORD).map((s) => `<marker id="wmA-${s}" class="wm-mk s-${s}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z"/></marker>`).join("")}
          </defs><g class="wm-paths"></g><path class="wm-temp" d=""/></svg>
          <div class="wm-nodes"></div>
          <div class="wm-labels"></div>
        </div>
        <div class="wm-tools glass-panel" role="toolbar" aria-label="Map view">
          <button class="btn small ghost wm-palon" data-wm-pal aria-label="Show the add panel">${ICONS.plusCircle}Add</button>
          <button class="icon-btn" data-wm-tool="out" aria-label="Zoom out">−</button><span class="num" data-wm-zoom>100%</span>
          <button class="icon-btn" data-wm-tool="in" aria-label="Zoom in">+</button>
          <button class="btn small ghost" data-wm-tool="fit">Fit</button>
          ${d.can_edit ? `<button class="btn small ghost" data-wm-tool="tidy" data-tip="Line the boxes up again: sources left, destinations right">Tidy up</button>` : ""}</div>
        <div class="wm-hint" hidden></div>
      </div>
      <aside class="wm-panel glass-panel" aria-live="polite"></aside></div>`;
    const root = host.firstElementChild;
    M = { host, root, data: d, sel: null, drag: null, view: { x: 40, y: 40, z: 1 },
      view_el: root.querySelector(".wm-view"), world: root.querySelector(".wm-world"), paths: root.querySelector(".wm-paths"), tempEl: root.querySelector(".wm-temp"),
      nodesEl: root.querySelector(".wm-nodes"), labelsEl: root.querySelector(".wm-labels"), pal: root.querySelector(".wm-pal"), panel: root.querySelector(".wm-panel"), nodes: null, links: [] };
    rebuild();
    let saved = null;
    try { saved = JSON.parse(localGet("wmView") || "null"); } catch { saved = null; }
    if (saved && isFinite(saved.x) && isFinite(saved.z)) { M.view = saved; applyView(); } else requestAnimationFrame(() => M && fit());
    applyView();
    panelEmpty();
    const v = M.view_el;
    v.addEventListener("pointerdown", onDown);
    v.addEventListener("pointermove", onMove);
    v.addEventListener("pointerup", onUp);
    v.addEventListener("pointercancel", () => { M.drag = null; M.tempEl.setAttribute("d", ""); });
    v.addEventListener("wheel", onWheel, { passive: false });
    v.addEventListener("dragover", onDragOver);
    v.addEventListener("dragleave", onDragLeave);
    v.addEventListener("drop", onDrop);
    root.addEventListener("click", onClick);
    root.addEventListener("click", (e) => {
      if (!e.target.closest("[data-wm-pal]")) return;
      root.classList.toggle("pal-off");
      if (innerWidth >= 1024) localSet("wmPal", root.classList.contains("pal-off") ? "0" : "1");
    });
    document.addEventListener("keydown", onKey);
    schedule();
  }
  // From the file browser's menu: put a folder on the map without opening it.
  async function addFromBrowser(share, path) {
    const d = await api("/api/pipelines");
    const tmp = M;
    M = { data: d };  // specFor reads the drives list
    const spec = specFor(share, path);
    M = tmp;
    const key = spec.t === "folder" ? "folder:" + pkey(spec.share, spec.path) : `${spec.t}:${spec.id}`;
    const nodes = (d.map || []).slice();
    if (nodes.some((s) => (s.t === "folder" ? "folder:" + pkey(s.share, s.path) : `${s.t}:${s.id}`) === key)) return false;
    const y = nodes.length ? Math.max(...nodes.map((s) => s.y)) + 140 : 0;
    nodes.push({ ...spec, x: 0, y });
    await postJSON("/api/pipelines/map", { nodes });
    return true;
  }
  document.addEventListener("dragstart", onDragStart);
  window.WormMap = { mount, update, unmount, refresh, addFromBrowser, mounted: () => !!(M && document.body.contains(M.root)) };
})();
