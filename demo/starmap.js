/* Starmap: the home screen's 3D map of everything Stargate connects.
   The Gateway (this hub) is the star in the middle, inside a station ring
   that holds the Cargo hold (disk space), the Airlock (virus check) and the
   Docks (drives plugged into the hub). Linked computers are planets, phones
   and tablets are shuttles, cloud accounts and remote computers are stars,
   pipelines are wormholes and copies in progress travel as light.
   Fed only by this hub's own API (app.js builds the model). three.js r187 is
   bundled in /vendor/three; nothing is loaded from anywhere else.
   One look: Hologram. */
"use strict";
(() => {
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, k) => a + (b - a) * k;
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const RING = 62, deg = Math.PI / 180;
  const HOLD_A = Array.from({ length: 10 }, (_, i) => (-62 + i * 12.5) * deg);
  const AIRLOCK_A = 148 * deg;
  const DOCK_A = [196, 220, 244, 268].map((d) => d * deg);
  const onRing = (a, out = 0, y = 0) => [Math.cos(a) * (RING + out), y, Math.sin(a) * (RING + out)];
  const TEX = ["rock", "gas", "ice"], ATMO = [0x7cc4ff, 0xffb27a, 0xc8d6ff, 0x9bf2c8, 0xf5a3ff];
  const STAR_POS = [[-330, 120, -280], [360, 95, -250], [-60, 210, -420], [420, -40, 160], [-420, -30, 120]];
  const hash = (s) => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };

  // ---------------------------------------------------------------- textures
  function noise2(seed, P = 64, H = 40) {
    const g = new Float32Array(P * H); let s = seed || 1; const r = () => (s = (s * 16807) % 2147483647) / 2147483647;
    for (let i = 0; i < g.length; i++) g[i] = r();
    const sm = (t) => t * t * (3 - 2 * t);
    return (x, y, period) => { const xi = Math.floor(x), yi = Math.floor(y), xf = sm(x - xi), yf = sm(y - yi); const p = Math.min(P, period), a = (xi % p + p) % p, b = (a + 1) % p, c = clamp(yi, 0, H - 1), d = clamp(yi + 1, 0, H - 1);
      return lerp(lerp(g[c * P + a], g[c * P + b], xf), lerp(g[d * P + a], g[d * P + b], xf), yf); };
  }
  const PAL = {
    rock: [[0, [14, 44, 100]], [.47, [30, 96, 165]], [.51, [205, 188, 135]], [.58, [70, 138, 78]], [.76, [46, 98, 58]], [.9, [150, 140, 128]], [1, [245, 247, 250]]],
    gas: [[0, [110, 52, 28]], [.3, [196, 110, 54]], [.5, [238, 190, 125]], [.7, [176, 92, 58]], [1, [252, 226, 186]]],
    ice: [[0, [84, 102, 165]], [.4, [146, 166, 220]], [.7, [212, 222, 246]], [1, [250, 252, 255]]],
  };
  function palAt(p, v) { for (let i = 1; i < p.length; i++) if (v <= p[i][0]) { const k = (v - p[i - 1][0]) / (p[i][0] - p[i - 1][0]); return p[i - 1][1].map((c, j) => lerp(c, p[i][1][j], k)); } return p[p.length - 1][1]; }
  function planetCanvas(kind, seed) {
    const W = 768, H = 384, cv = document.createElement("canvas"); cv.width = W; cv.height = H;
    const g = cv.getContext("2d"), img = g.createImageData(W, H), n = noise2(seed), n2 = noise2(seed + 99), n3 = noise2(seed + 7);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      let v; const lat = Math.abs(y - H / 2) / (H / 2), X = x * 512 / W, Y = y * 256 / H;
      if (kind === "gas") { const warp = n(X / 64, Y / 40, 8) * 2.2; v = .5 + .5 * Math.sin(Y / 11 + warp * 2.4 + n2(X / 32, Y / 20, 16) * 1.3); v = v * .82 + n(X / 16, Y / 12, 32) * .18; }
      else { v = 0; let amp = .55, f = 1; for (let o = 0; o < 4; o++) { v += n(X / 64 * f, Y / 44 * f, 8 * f) * amp; amp *= .5; f *= 2; } v = clamp((v - .1) * 1.15, 0, 1);
        if (kind === "ice") v = clamp(v * .65 + .35 * (.5 + .5 * Math.sin(Y / 14 + v * 4)), 0, 1);
        if (kind === "rock") v = lerp(v, .97, clamp((lat - .8) * 7, 0, 1)); }
      let c = palAt(PAL[kind], v);
      if (kind === "rock") { const cl = clamp((n3(X / 40, Y / 22, 13) * .7 + n3(X / 14, Y / 10, 37) * .3 - .56) * 3.2, 0, .85); c = c.map((q) => lerp(q, 255, cl)); }
      const i = (y * W + x) * 4; img.data[i] = c[0]; img.data[i + 1] = c[1]; img.data[i + 2] = c[2]; img.data[i + 3] = 255;
    }
    g.putImageData(img, 0, 0);
    const grey = document.createElement("canvas"); grey.width = W; grey.height = H; const gg = grey.getContext("2d");
    gg.drawImage(cv, 0, 0); gg.globalCompositeOperation = "saturation"; gg.fillStyle = "#808080"; gg.fillRect(0, 0, W, H); gg.globalCompositeOperation = "multiply"; gg.fillStyle = "#6b6f78"; gg.fillRect(0, 0, W, H);
    return [cv, grey];
  }
  function radialTex(T, stops, size = 128) {
    const c = document.createElement("canvas"); c.width = c.height = size; const g = c.getContext("2d"); const gr = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    stops.forEach(([o, col]) => gr.addColorStop(o, col)); g.fillStyle = gr; g.fillRect(0, 0, size, size); return new T.CanvasTexture(c);
  }
  function ringMarkTex(T) {
    const c = document.createElement("canvas"); c.width = c.height = 128; const g = c.getContext("2d"); g.strokeStyle = "#fff"; g.lineWidth = 5; g.lineCap = "round";
    for (let i = 0; i < 4; i++) { g.beginPath(); g.arc(64, 64, 56, i * Math.PI / 2 + .25, i * Math.PI / 2 + Math.PI / 2 - .25); g.stroke(); }
    return new T.CanvasTexture(c);
  }
  function bandRingTex(T, inner, outer) {
    const S2 = 512, c = document.createElement("canvas"); c.width = c.height = S2; const g = c.getContext("2d"); const n = noise2(5);
    for (let r = Math.floor(inner * S2 / 2); r < S2 / 2; r++) { const k = (r - inner * S2 / 2) / ((outer - inner) * S2 / 2); const v = n(k * 40, 0, 64); const a = clamp(.25 + v * .6 - (k > .55 && k < .6 ? .5 : 0), 0, .9) * Math.sin(Math.min(1, k) * Math.PI) ** .3;
      g.strokeStyle = `rgba(${200 + v * 50},${205 + v * 40},230,${a})`; g.lineWidth = 1.5; g.beginPath(); g.arc(S2 / 2, S2 / 2, r, 0, 6.2832); g.stroke(); }
    return new T.CanvasTexture(c);
  }
  function starShape(T, R, pinch) { const c = R * pinch, s = new T.Shape(); s.moveTo(0, R); s.quadraticCurveTo(c, c, R, 0); s.quadraticCurveTo(c, -c, 0, -R); s.quadraticCurveTo(-c, -c, -R, 0); s.quadraticCurveTo(-c, c, 0, R); return s; }

  const wormVert = `varying vec2 vUv; varying vec3 vN; varying vec3 vV; void main(){ vUv=uv; vec4 mv=modelViewMatrix*vec4(position,1.0); vN=normalize(normalMatrix*normal); vV=normalize(-mv.xyz); gl_Position=projectionMatrix*mv; }`;
  const wormFrag = `uniform float uTime; uniform float uSpeed; uniform vec3 uColor; uniform float uOpacity; uniform float uDash; varying vec2 vUv; varying vec3 vN; varying vec3 vV;
    void main(){ float s=fract(vUv.x*16.0-uTime*uSpeed); float band=smoothstep(0.0,0.12,s)*smoothstep(0.55,0.25,s); float sw=0.5+0.5*sin(vUv.y*6.2832*2.0+vUv.x*40.0-uTime*uSpeed*6.0);
      float edge=pow(sin(vUv.x*3.14159),0.6); float fres=pow(1.0-abs(dot(vN,vV)),1.6); float dash = uDash>0.5 ? step(0.5,fract(vUv.x*20.0)) : 1.0;
      float a=(0.18+0.7*band+0.25*sw*fres)*edge*(0.35+fres)*uOpacity*dash; gl_FragColor=vec4(uColor*(0.55+0.55*band),a*0.8); }`;
  const atmoFrag = `uniform vec3 uColor; uniform float uOpacity; varying vec3 vN; varying vec3 vV; void main(){ float f=pow(0.75-dot(vN,vV),3.0); gl_FragColor=vec4(uColor, clamp(f,0.0,1.0)*uOpacity); }`;
  // twinkling background stars
  const starVert = `attribute float aPh; attribute float aSz; uniform float uTime; uniform float uPR; varying vec3 vC; varying float vA;
    void main(){ vC=color; vA=0.62+0.38*sin(uTime*(0.5+fract(aPh*7.0)*1.9)+aPh*6.2832); gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); gl_PointSize=aSz*uPR; }`;
  const starFrag = `varying vec3 vC; varying float vA; void main(){ float r=length(gl_PointCoord-0.5); float a=smoothstep(0.5,0.0,r); gl_FragColor=vec4(vC*vA, a*a); }`;
  // Hologram: lit by its edges, with scan lines; colours come from what it shows
  const HOLO_GLSL = `{ vec3 vv=normalize(vViewPosition); float fr=pow(1.0-abs(dot(normalize(normal),vv)),2.0);
      float lum=dot(outgoingLight,vec3(0.299,0.587,0.114)); float e=clamp(max(max(totalEmissiveRadiance.r,totalEmissiveRadiance.g),totalEmissiveRadiance.b),0.0,1.0);
      vec3 tint=mix(vec3(0.16,0.72,1.0),totalEmissiveRadiance/max(e,0.001),e*0.85); float scan=0.78+0.22*sin(gl_FragCoord.y*1.7);
      gl_FragColor=vec4(tint*(0.02+0.75*fr+0.18*lum+0.45*e)*scan*max(diffuseColor.a,0.45)*HOLO_DIM,1.0); }`;
  // Hologram's last touch: scan lines, a slight colour split at the edges, a vignette
  const holoPass = { uniforms: { tDiffuse: { value: null }, uTime: { value: 0 }, uH: { value: 600 } },
    vertexShader: `varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
    fragmentShader: `uniform sampler2D tDiffuse; uniform float uTime; uniform float uH; varying vec2 vUv;
      void main(){ vec2 d=vUv-0.5; float r=dot(d,d); vec3 c=vec3(texture2D(tDiffuse,vUv+d*0.006).r,texture2D(tDiffuse,vUv).g,texture2D(tDiffuse,vUv-d*0.006).b);
        float scan=0.88+0.12*sin(vUv.y*uH*1.6+uTime*3.0); float sweep=0.06*smoothstep(0.04,0.0,abs(fract(vUv.y-uTime*0.07)-0.5));
        c=(c*scan+vec3(0.1,0.55,0.8)*sweep)*(1.0-r*1.1); gl_FragColor=vec4(c,1.0); }` };

  function webglOK() {
    try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") && window.THREE && THREE.OrbitControls && THREE.EffectComposer && THREE.OutputPass); } catch (e) { return false; }
  }

  // ---------------------------------------------------------------- the map
  function mount(root, opts = {}) {
    const onAct = opts.onAction || (() => {});
    try { localStorage.removeItem("smStyle"); } catch (e) { /* private mode */ }
    root.classList.add("starmap", "sm-holo");
    root.innerHTML = `<div class="sm-stage">
      <div class="sm-scene" tabindex="-1">
        <div class="sm-lbls"></div>
        <div class="sm-hint">Drag to orbit · scroll to zoom · click for details · double-click to follow</div>
        <div class="sm-tools">
          <button type="button" data-sm="zin" aria-label="Zoom in" title="Zoom in">+</button>
          <button type="button" data-sm="zout" aria-label="Zoom out" title="Zoom out">−</button>
          <button type="button" data-sm="reset" aria-label="Reset view" title="Reset view">⟲</button>
          <button type="button" data-sm="spin" aria-label="Turn slowly on its own" title="Turn slowly">↻</button>
          <button type="button" data-sm="saver" class="sm-saver" aria-label="Battery saver" title="Battery saver"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="7" width="16" height="10" rx="2"/><path d="M21 10.5v3"/><path class="sm-bolt" d="M11.5 8.5L8.5 12.5h3l-1 3 3-4h-3z"/></svg></button>
        </div>
        <div class="sm-layers">
          <button type="button" data-layer="labels" aria-pressed="true">Names</button>
          <button type="button" data-layer="wormholes" aria-pressed="true">Wormholes</button>
          <button type="button" data-layer="transit" aria-pressed="true">In transit</button>
          <button type="button" data-layer="stars" aria-pressed="true">Stars</button>
        </div>
        <div class="sm-tip" hidden></div>
      </div>
      <aside class="sm-panel" aria-label="Details"></aside>
    </div>
    <div class="sr-only" role="status" aria-live="polite"></div>
    <div class="sm-chips"></div>
    <div class="sm-objlist" aria-label="Everything on the map"></div>`;
    const q = (s) => root.querySelector(s);
    // Rewrite a part of the page only when what it shows has changed, so the
    // 15-second refresh doesn't drop keyboard focus or restart animations.
    const setHTML = (el, html) => { if (el._smHtml !== html) { el.innerHTML = html; el._smHtml = html; return true; } return false; };
    let lastHealth = null;
    const sceneEl = q(".sm-scene"), lblsEl = q(".sm-lbls");
    let M = null;              // the model from app.js
    let objs = [], byId = () => null, worms = [];
    let selected = null, hover = null, follow = null, simT = 0, frameN = 0, sig = "";
    let autoSpin = !reduce.matches && (() => { try { return localStorage.getItem("smSpin") !== "0"; } catch (e) { return true; } })();
    let camTween = null, pointer = null, hoverPick = () => {};
    const perf = { avg: 0, since: 0, level: 0, bloomScale: 1 };
    // experimental: battery saver. "auto" (the default) turns it on for phones
    // and tablets, on battery power and with Data Saver; "on" and "off" are
    // the owner's choice for this browser. Saver: at most 30 frames a second,
    // pixel ratio 1, and 4 a second (15 while turning) when nobody has touched
    // the map for 15 s and nothing is moving.
    let saverPref = (() => { try { return localStorage.getItem("smSaver") || "auto"; } catch (e) { return "auto"; } })();
    let onBattery = false, lastInput = performance.now(), saverIdle = false;
    const phoneLike = matchMedia("(pointer: coarse)").matches && Math.min(screen.width, screen.height) < 820;
    const saveData = !!(navigator.connection && navigator.connection.saveData);
    const saverOn = () => saverPref === "on" || (saverPref === "auto" && (phoneLike || onBattery || saveData));
    if (navigator.getBattery) navigator.getBattery().then((b) => { const u = () => { onBattery = !b.charging; applySaver(); }; u(); b.addEventListener("chargingchange", u); }).catch(() => {});
    function applySaver() {
      const btn = q("[data-sm=saver]");
      if (btn) {
        const on = saverOn();
        btn.setAttribute("aria-pressed", on);
        btn.dataset.mode = saverPref;
        btn.title = `Battery saver: ${saverPref === "auto" ? `automatic (${on ? "on now" : "off now"})` : saverPref}. Click to change.`;
      }
      if (!G.renderer) return;
      const dpr = Math.min(2, devicePixelRatio || 1);
      G.renderer.setPixelRatio(saverOn() ? Math.min(1, dpr) : perf.level >= 2 ? 1 : perf.level === 1 ? Math.min(1.5, dpr) : dpr);
      resize();
    }
    for (const ev of ["pointerdown", "pointermove", "wheel", "keydown", "touchstart"]) root.addEventListener(ev, () => { lastInput = performance.now(); }, { passive: true });
    const ease = (dt, rate) => 1 - Math.exp(-dt * rate);  // frame-rate independent smoothing
    const layers = { labels: true, wormholes: true, transit: true, stars: true };
    const G = {}, labels = new Map();
    let pickables = [], raf = 0, alive = true;
    const gl = webglOK();

    function model(m) {
      const o = [];
      o.push({ id: "gate", kind: "gateway", name: m.hub.name, on: true, r: 18 });
      o.push({ id: "hold", kind: "hold", name: "Cargo hold", on: true, r: 14 });
      o.push({ id: "airlock", kind: "airlock", name: "Airlock", on: true, r: 10 });
      o.push({ id: "docks", kind: "docks", name: "Docks", on: true, r: 10 });
      m.planets.forEach((p, i) => { const h = hash(p.id); o.push({ ...p, kind: "planet", orbit: 150 + i * 56, phase: (h % 628) / 100, speed: .05 / (1 + i * .35), r: 10 + (h % 6), tex: TEX[i % 3], incl: ((h >> 4) % 17 - 8) / 100, ring: i % 3 === 2, atmo: ATMO[i % ATMO.length], seed: 11 + (h % 97) }); });
      const ns = m.shuttles.length;
      m.shuttles.forEach((s, i) => o.push({ ...s, kind: "shuttle", orbit: 104, phase: i / Math.max(1, ns) * 6.2832 + .4, speed: .2, r: 6 }));
      let dock = 0;
      const kids = {};
      m.pods.forEach((p) => { if (p.parent && m.planets.some((x) => x.id === p.parent)) { kids[p.parent] = (kids[p.parent] || 0) + 1; o.push({ ...p, kind: "pod", r: 3.6, idx: kids[p.parent] - 1 }); } else if (dock < 4) o.push({ ...p, parent: null, kind: "pod", dock: dock++, r: 5 }); });
      m.stars.forEach((s, i) => o.push({ ...s, kind: "star", pos: STAR_POS[i % STAR_POS.length], color: s.type === "cloud" ? 0xffc14d : 0x2dd4bf, r: 10 }));
      const ids = new Set(o.map((x) => x.id));
      const w = m.worms.filter((x) => ids.has(x.from) && ids.has(x.to) && x.from !== x.to).map((x) => ({ ...x, kind: "wormhole" }));
      return [o, w];
    }
    function worldPos(o) {
      switch (o.kind) {
        case "gateway": return [0, 0, 0];
        case "hold": return onRing(HOLD_A[4] + 6 * deg, 9);
        case "airlock": return onRing(AIRLOCK_A, 12);
        case "docks": return onRing((DOCK_A[1] + DOCK_A[2]) / 2, 8);
        case "planet": { const a = o.phase + simT * o.speed; return [Math.cos(a) * o.orbit, Math.sin(a) * o.orbit * o.incl, Math.sin(a) * o.orbit]; }
        case "shuttle": {
          if (!o.on) { if (o.parkA === undefined) o.parkA = o.phase + simT * o.speed; return [Math.cos(o.parkA) * 92, -16, Math.sin(o.parkA) * 92]; }
          if (o.parkA !== undefined) { o.phase = o.parkA - simT * o.speed; o.parkA = undefined; }
          const a = o.phase + simT * o.speed; return [Math.cos(a) * o.orbit, Math.sin(a * 2) * 7, Math.sin(a) * o.orbit];
        }
        case "pod": { if (o.parent) { const p = byId(o.parent); if (p) { const pp = worldPos(p), a = simT * .6 + o.idx * 2.1; return [pp[0] + Math.cos(a) * (p.r + 9), pp[1] + 4, pp[2] + Math.sin(a) * (p.r + 9)]; } } return onRing(DOCK_A[o.dock || 0], 13); }
        case "star": return o.pos;
      }
      return [0, 0, 0];
    }
    const sections = () => Math.min(10, Math.round((M.disk.pct || 0) / 10));
    function health() {
      const failed = worms.find((w) => w.status === "failed");
      if (M.blocked) return { cls: "bad", text: `${M.blocked} file${M.blocked === 1 ? "" : "s"} held in the Airlock` };
      if (failed) return { cls: "bad", text: `Wormhole “${failed.name}” failed` };
      if (M.disk.pct >= 90) return { cls: "warn", text: "Cargo hold nearly full" };
      if (M.connection === false) return { cls: "warn", text: "Disconnected: only this computer can reach it" };
      const st = objs.find((o) => o.kind === "star" && !o.on);
      if (st) return { cls: "warn", text: `${st.name} not connected` };
      return { cls: "", text: "All systems normal" };
    }

    // ---- 3D build (again whenever the set of things changes) ----
    function glowTex() { return G.glowTex || (G.glowTex = radialTex(THREE, [[0, "rgba(255,255,255,1)"], [.2, "rgba(255,255,255,.55)"], [.5, "rgba(255,255,255,.12)"], [1, "rgba(255,255,255,0)"]])); }
    function glowSprite(color, size, opacity = 1) { const T = THREE; const s = new T.Sprite(new T.SpriteMaterial({ map: glowTex(), color, transparent: true, opacity, blending: T.AdditiveBlending, depthWrite: false })); s.scale.set(size, size, 1); return s; }
    // Canvas textures hold colours as the eye sees them (sRGB)
    function ctex(c, color = true) { const t = new THREE.CanvasTexture(c); if (color) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = G.aniso || 1; return t; }
    // Every lit surface is made here, as a Hologram material. The objects
    // keep their colour, emissive and opacity properties, which is what the
    // per-frame code changes.
    function std(p) {
      const T = THREE;
      // dim: structure that shouldn't glow in Hologram
      const dim = p.dim ? .32 : 1; p = { ...p }; delete p.dim;
      let m;
      m = new T.MeshStandardMaterial(p);
      Object.assign(m, { transparent: true, depthWrite: false, blending: T.AdditiveBlending, side: T.FrontSide });
      m.onBeforeCompile = (sh) => { sh.fragmentShader = "#define HOLO_DIM " + dim.toFixed(2) + "\n" + sh.fragmentShader.replace("#include <opaque_fragment>", "#include <opaque_fragment>\n" + HOLO_GLSL); };
      m.customProgramCacheKey = () => "holo" + dim;
      m.userData.dim = dim < 1;
      return m;
    }
    // Hologram: the edges of hard shapes, and a globe of lines for round ones
    function edgeLines(mesh, col, op) {
      const T = THREE; const l = new T.LineSegments(new T.EdgesGeometry(mesh.geometry, 28), new T.LineBasicMaterial({ color: col, transparent: true, opacity: op, blending: T.AdditiveBlending, depthWrite: false })); l.raycast = () => {}; mesh.add(l); return l;
    }
    function globeLines(r, col, op) {
      const T = THREE, pts = [];
      for (let i = 1; i < 8; i++) { const la = -Math.PI / 2 + i * Math.PI / 8, y = Math.sin(la) * r, rr = Math.cos(la) * r; for (let j = 0; j < 48; j++) { const a = j / 48 * 6.2832, b = (j + 1) / 48 * 6.2832; pts.push(Math.cos(a) * rr, y, Math.sin(a) * rr, Math.cos(b) * rr, y, Math.sin(b) * rr); } }
      for (let i = 0; i < 12; i++) { const a = i / 12 * 6.2832; for (let j = 0; j < 24; j++) { const u = -Math.PI / 2 + j / 24 * Math.PI, v = u + Math.PI / 24; pts.push(Math.cos(u) * Math.cos(a) * r, Math.sin(u) * r, Math.cos(u) * Math.sin(a) * r, Math.cos(v) * Math.cos(a) * r, Math.sin(v) * r, Math.cos(v) * Math.sin(a) * r); } }
      const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(pts, 3));
      return new T.LineSegments(g, new T.LineBasicMaterial({ color: col, transparent: true, opacity: op, blending: T.AdditiveBlending, depthWrite: false }));
    }
    function circle(r, y, col, op, dashed) {
      const T = THREE, pts = []; for (let i = 0; i <= 160; i++) { const a = i / 160 * 6.2832; pts.push(new T.Vector3(Math.cos(a) * r, y, Math.sin(a) * r)); }
      const l = new T.Line(new T.BufferGeometry().setFromPoints(pts), dashed ? new T.LineDashedMaterial({ color: col, dashSize: 4, gapSize: 5, transparent: true, opacity: op }) : new T.LineBasicMaterial({ color: col, transparent: true, opacity: op, blending: T.AdditiveBlending, depthWrite: false }));
      if (dashed) l.computeLineDistances(); return l;
    }
    function proxy(o, r) { const T = THREE; const m = new T.Mesh(new T.SphereGeometry(r, 8, 6), new T.MeshBasicMaterial({ visible: false })); m.userData.oid = o.id; pickables.push(m); return m; }

    function buildBase() {
      const T = THREE;
      const renderer = new T.WebGLRenderer({ antialias: false, powerPreference: "high-performance" });  // smoothing is done by the composer (MSAA)
      renderer.setPixelRatio(Math.min(2, devicePixelRatio || 1)); renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
      G.aniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      renderer.domElement.className = "sm-canvas";
      sceneEl.prepend(renderer.domElement);
      const camera = new T.PerspectiveCamera(42, 1.6, 1, 6000);
      camera.position.set(-175, 150, 215);
      const controls = new T.OrbitControls(camera, renderer.domElement);
      Object.assign(controls, { enableDamping: true, dampingFactor: .05, minDistance: 80, maxDistance: 1100, enablePan: false, autoRotateSpeed: .35, rotateSpeed: .6, zoomSpeed: .8, maxPolarAngle: Math.PI * .92 });
      Object.assign(G, { T, renderer, camera, controls, ray: new T.Raycaster(), v: new T.Vector3() });
      new ResizeObserver(resize).observe(sceneEl);
    }
    function buildScene() {
      const T = THREE;
      if (G.scene) { G.scene.traverse((x) => { if (x.geometry) x.geometry.dispose(); if (x.material) [].concat(x.material).forEach((m) => { if (m.map && m.map !== G.glowTex) m.map.dispose(); if (m.uniforms && m.uniforms.tDiffuse) return; m.dispose(); }); }); }
      pickables = [];
      const scene = new T.Scene(); G.scene = scene;
      G.starMats = [];
      for (const [n, size, br] of [[2600, 1.5, .8], [380, 3.2, 1]]) {
        const pos = new Float32Array(n * 3), col = new Float32Array(n * 3), ph = new Float32Array(n), sz = new Float32Array(n);
        let s = 7; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
        for (let i = 0; i < n; i++) { const u = rnd() * 2 - 1, a = rnd() * 6.2832, r = Math.sqrt(1 - u * u), d = 2200 + rnd() * 500; pos.set([r * Math.cos(a) * d, u * d, r * Math.sin(a) * d], i * 3);
          const h = rnd(), b = (.45 + rnd() * .55) * br; col.set([b * .35, b * .85, b], i * 3); ph[i] = rnd(); sz[i] = size * (.6 + rnd() * .8); }
        const g = new T.BufferGeometry(); g.setAttribute("position", new T.BufferAttribute(pos, 3)); g.setAttribute("color", new T.BufferAttribute(col, 3)); g.setAttribute("aPh", new T.BufferAttribute(ph, 1)); g.setAttribute("aSz", new T.BufferAttribute(sz, 1));
        const m = new T.ShaderMaterial({ vertexShader: starVert, fragmentShader: starFrag, vertexColors: true, uniforms: { uTime: { value: 0 }, uPR: { value: G.renderer.getPixelRatio() } }, transparent: true, depthWrite: false, blending: T.AdditiveBlending });
        G.starMats.push(m); scene.add(new T.Points(g, m));
      }
      // three.js now uses physical light units; these match the old look
      scene.add(new T.AmbientLight(0x3a4466, .9 * Math.PI));
      scene.add(new T.HemisphereLight(0x8aa4ff, 0x0a0c18, .25 * Math.PI));
      const sun = new T.PointLight(0xdfe9ff, 1.7 * Math.PI, 0, 0); scene.add(sun); G.sun = sun;
      { const grid = new T.PolarGridHelper(760, 16, 12, 96, 0x1d6f8f, 0x0d3a52); grid.position.y = -24; grid.material.transparent = true; grid.material.opacity = .13; grid.material.blending = T.AdditiveBlending; grid.material.depthWrite = false; scene.add(grid); }
      for (const o of objs.filter((x) => x.kind === "planet")) { const c = circle(o.orbit, 0, 0x3fc8ff, .14, false); c.rotation.x = -Math.atan(o.incl); scene.add(c); }
      const gate = byId("gate");
      // the Gateway: a four-point star
      const gw = new T.Group(); scene.add(gw);
      const starGeo = new T.ExtrudeGeometry(starShape(T, gate.r, .17), { depth: 3, bevelEnabled: true, bevelThickness: 2.2, bevelSize: 1.6, bevelSegments: 4, curveSegments: 18 }); starGeo.center();
      const starMat = std({ color: 0xffffff, emissive: 0x8fb8ff, emissiveIntensity: 1, metalness: .2, roughness: .25 });
      const star = new T.Mesh(starGeo, starMat); gw.add(star);
      const rays = new T.Mesh(new T.ShapeGeometry(starShape(T, gate.r * 2.6, .04), 24), new T.MeshBasicMaterial({ color: 0x6fa0ff, transparent: true, opacity: .07, blending: T.AdditiveBlending, depthWrite: false, side: T.DoubleSide }));
      const rays2 = new T.Mesh(new T.ShapeGeometry(starShape(T, gate.r * 2, .1), 24), rays.material.clone()); rays2.material.opacity = .1;
      gw.add(rays, rays2);
      const core = glowSprite(0x9cc2ff, 80, .55); gw.add(core, glowSprite(0xffffff, 22, .7));
      gw.add(proxy(gate, gate.r * 1.2));
      Object.assign(G, { star, starMat, rays, rays2, core });
      // the station ring
      const metal = std({ color: 0x9aa6c2, metalness: .7, roughness: .45, dim: true });
      const darkMetal = std({ color: 0x5d6a88, metalness: .8, roughness: .45, dim: true });
      const ring = new T.Mesh(new T.TorusGeometry(RING, 2.4, 24, 220), metal); ring.rotation.x = Math.PI / 2; scene.add(ring);
      const ring2 = new T.Mesh(new T.TorusGeometry(RING - 4.5, .8, 12, 200), darkMetal); ring2.rotation.x = Math.PI / 2; scene.add(ring2);
      for (let i = 0; i < 4; i++) { const a = i * Math.PI / 2 + Math.PI / 4, len = RING - 22; const sp = new T.Mesh(new T.CylinderGeometry(.9, .9, len, 10), darkMetal); sp.position.set(Math.cos(a) * (22 + len / 2), 0, Math.sin(a) * (22 + len / 2)); sp.rotation.z = Math.PI / 2; sp.rotation.y = -a; scene.add(sp); }
      const ringProxy = new T.Mesh(new T.TorusGeometry(RING, 5, 6, 60), new T.MeshBasicMaterial({ visible: false })); ringProxy.rotation.x = Math.PI / 2; ringProxy.userData.oid = "gate"; pickables.push(ringProxy); scene.add(ringProxy);
      const NL = 72, lp = new Float32Array(NL * 3), lc = new Float32Array(NL * 3);
      for (let i = 0; i < NL; i++) { const a = i / NL * 6.2832; lp.set([Math.cos(a) * (RING + 2.6), 1.2, Math.sin(a) * (RING + 2.6)], i * 3); }
      const lg = new T.BufferGeometry(); lg.setAttribute("position", new T.BufferAttribute(lp, 3)); lg.setAttribute("color", new T.BufferAttribute(lc, 3));
      const lights = new T.Points(lg, new T.PointsMaterial({ size: 3, map: glowTex(), vertexColors: true, transparent: true, opacity: .35, blending: T.AdditiveBlending, depthWrite: false })); scene.add(lights);
      Object.assign(G, { lights, lc, NL });
      const placeOnRing = (obj, a, out, y = 0) => { obj.position.set(Math.cos(a) * (RING + out), y, Math.sin(a) * (RING + out)); obj.rotation.y = -a; };
      G.sections = HOLD_A.map((a) => {
        const g = new T.Group(); placeOnRing(g, a, 9);
        const shell = new T.Mesh(new T.BoxGeometry(9, 8.5, 11), std({ color: 0x9fb0d6, metalness: .6, roughness: .3, transparent: true, opacity: .22, depthWrite: false }));
        const edges = new T.LineSegments(new T.EdgesGeometry(shell.geometry), new T.LineBasicMaterial({ color: 0xb9ccff, transparent: true, opacity: .75 }));
        const fill = new T.Mesh(new T.BoxGeometry(7.6, 7, 9.6), std({ color: 0x1b4fd0, emissive: 0x2b7fff, emissiveIntensity: .9, metalness: .3, roughness: .5 }));
        const arm = new T.Mesh(new T.BoxGeometry(6, 1.6, 1.6), darkMetal); arm.position.x = -6.5;
        g.add(fill, shell, edges, arm); g.rotation.y = -a; scene.add(g);
        const pk = new T.Mesh(new T.BoxGeometry(10, 9, 12), new T.MeshBasicMaterial({ visible: false })); pk.userData.oid = "hold"; pickables.push(pk); g.add(pk);
        return { fill };
      });
      { const g = new T.Group(); placeOnRing(g, AIRLOCK_A, 12);
        const body = new T.Mesh(new T.CylinderGeometry(5.2, 5.2, 16, 40, 1, true), std({ color: 0xb8c2d8, metalness: .6, roughness: .4, side: T.DoubleSide })); body.rotation.z = Math.PI / 2;
        const glass = new T.Mesh(new T.CylinderGeometry(4.9, 4.9, 15.6, 40), std({ color: 0x223355, metalness: .1, roughness: .1, transparent: true, opacity: .55 })); glass.rotation.z = Math.PI / 2;
        const doorMat = std({ color: 0x222233, emissive: 0x22c55e, emissiveIntensity: 1.4 });
        const d1 = new T.Mesh(new T.TorusGeometry(5.3, .9, 12, 40), doorMat); d1.rotation.y = Math.PI / 2; d1.position.x = -8;
        const d2 = d1.clone(); d2.position.x = 8;
        const hatch = new T.Mesh(new T.CircleGeometry(4.6, 32), std({ color: 0x8a96b2, metalness: .8, roughness: .35, side: T.DoubleSide })); hatch.rotation.y = Math.PI / 2; hatch.position.x = 8.1;
        const stripes = new T.Mesh(new T.CylinderGeometry(5.35, 5.35, 2, 40, 1, true), std({ color: 0xf5b301, metalness: .3, roughness: .5, side: T.DoubleSide })); stripes.rotation.z = Math.PI / 2; stripes.position.x = 4;
        const inner = glowSprite(0xffb020, 26, 0); const beacon = glowSprite(0xffb020, 14, 0); beacon.position.y = 7.5;
        const neck = new T.Mesh(new T.BoxGeometry(5, 2.2, 2.2), darkMetal); neck.position.x = -10;
        g.add(body, glass, stripes, d1, d2, hatch, inner, beacon, neck); g.rotation.y = -AIRLOCK_A; scene.add(g);
        const pk = new T.Mesh(new T.CylinderGeometry(6.5, 6.5, 20, 8), new T.MeshBasicMaterial({ visible: false })); pk.rotation.z = Math.PI / 2; pk.userData.oid = "airlock"; pickables.push(pk); g.add(pk);
        Object.assign(G, { doorMat, airInner: inner, beacon });
      }
      G.docks = DOCK_A.map((a) => {
        const g = new T.Group(); placeOnRing(g, a, 5);
        const port = new T.Mesh(new T.CylinderGeometry(2.6, 3.2, 7, 24), darkMetal); port.rotation.z = Math.PI / 2;
        const rimMat = std({ color: 0x111827, emissive: 0x3b82f6, emissiveIntensity: .6 });
        const rim = new T.Mesh(new T.TorusGeometry(2.7, .5, 10, 28), rimMat); rim.rotation.y = Math.PI / 2; rim.position.x = 3.6;
        g.add(port, rim); g.rotation.y = -a; scene.add(g);
        const pk = new T.Mesh(new T.BoxGeometry(8, 7, 7), new T.MeshBasicMaterial({ visible: false })); pk.userData.oid = "docks"; pickables.push(pk); g.add(pk);
        return { rimMat };
      });
      // cargo pods (drives): rectangular boxes with lights
      for (const o of objs.filter((x) => x.kind === "pod")) {
        const g = new T.Group(); const w = o.r * 2;
        const box = new T.Mesh(new T.BoxGeometry(w * 1.3, w * .7, w * .8), std({ color: o.parent ? 0xe07b39 : 0xd9a441, metalness: .75, roughness: .3 }));
        const strip = new T.Mesh(new T.BoxGeometry(w * 1.32, w * .12, w * .2), std({ color: 0x000000, emissive: 0x4ade80, emissiveIntensity: 1.6 })); strip.position.y = w * .2; strip.position.z = w * .41;
        const strip2 = strip.clone(); strip2.position.z = -w * .41;
        g.add(box, strip, strip2, proxy(o, o.r * 1.6)); scene.add(g); o.g = g;
      }
      // planets: shaded spheres
      for (const o of objs.filter((x) => x.kind === "planet")) {
        const [cv, grey] = planetCanvas(o.tex, o.seed);
        o.texOn = ctex(cv); o.texOff = ctex(grey);
        const g = new T.Group(); scene.add(g); o.g = g;
        const ball = new T.Mesh(new T.SphereGeometry(o.r, 64, 48), std({ map: o.texOn, roughness: .85, metalness: 0 })); ball.rotation.z = .35; g.add(ball); o.ball = ball;
        const atmo = new T.Mesh(new T.SphereGeometry(o.r * 1.13, 48, 32), new T.ShaderMaterial({ vertexShader: wormVert, fragmentShader: atmoFrag, uniforms: { uColor: { value: new T.Color(0x2fbfff) }, uOpacity: { value: .22 } }, transparent: true, blending: T.AdditiveBlending, side: T.BackSide, depthWrite: false }));
        g.add(atmo); o.atmoMesh = atmo; o.extras = [];
        { const gl2 = globeLines(o.r * 1.01, 0x63d8ff, .2); g.add(gl2); o.extras.push(gl2); }
        if (o.ring) { const ri = 1.45, ro = 2.4; const rg = new T.Mesh(new T.RingGeometry(o.r * ri, o.r * ro, 128, 1), std({ map: ctex(bandRingTex(T, ri / ro, 1).image), transparent: true, side: T.DoubleSide, depthWrite: false, roughness: .9 })); rg.rotation.x = -Math.PI / 2 + .42; g.add(rg); o.ringMesh = rg; }
        g.add(proxy(o, o.r * 1.15));
      }
      // shuttles: triangular craft
      const shipGeo = (() => { const N = [0, 0, 11], L = [-7, -.8, -6], R = [7, -.8, -6], Tp = [0, 3.4, -5], B = [0, -1.6, -5];
        const tris = [N, L, Tp, N, Tp, R, N, R, B, N, B, L, L, B, Tp, R, Tp, B]; const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(tris.flat(), 3)); g.computeVertexNormals(); return g; })();
      for (const o of objs.filter((x) => x.kind === "shuttle")) {
        const g = new T.Group(); scene.add(g); o.g = g; const k = o.r / 6;
        const hull = new T.Mesh(shipGeo, std({ color: 0xe4ebff, metalness: .55, roughness: .3, flatShading: true })); hull.scale.setScalar(k); g.add(hull); o.hull = hull;
        const fin = new T.Mesh(new T.BoxGeometry(.6, 2.2, 4), std({ color: 0x2b7fff, emissive: 0x1d4ed8, emissiveIntensity: .6 })); fin.position.set(0, 3.2 * k, -4 * k); fin.scale.setScalar(k); g.add(fin);
        const eng = glowSprite(0x7fb4ff, 18 * k, 1); eng.position.z = -7 * k; g.add(eng); o.eng = eng;
        g.add(proxy(o, 9 * k));
      }
      // stars: cloud storage and remote computers
      for (const o of objs.filter((x) => x.kind === "star")) {
        const g = new T.Group(); g.position.set(...o.pos); scene.add(g); o.g = g;
        const m = new T.Mesh(new T.ExtrudeGeometry(starShape(T, o.r, .16), { depth: 1.5, bevelEnabled: true, bevelThickness: 1, bevelSize: .8, bevelSegments: 3 }), std({ color: 0xffffff, emissive: o.color, emissiveIntensity: 1.8 })); m.geometry.center(); g.add(m); o.starMesh = m;
        o.glow = glowSprite(o.color, 90, .9); g.add(o.glow); g.add(proxy(o, 16));
        const line = new T.Line(new T.BufferGeometry().setFromPoints([new T.Vector3(...o.pos), new T.Vector3(0, 0, 0)]), new T.LineDashedMaterial({ color: o.color, dashSize: 8, gapSize: 9, transparent: true, opacity: .5 })); line.computeLineDistances(); scene.add(line); o.line = line;
        o.runner = glowSprite(o.color, 14, 1); scene.add(o.runner);
      }
      // wormholes (pipelines)
      for (const w of worms) {
        const mat = new T.ShaderMaterial({ vertexShader: wormVert, fragmentShader: wormFrag, uniforms: { uTime: { value: 0 }, uSpeed: { value: .3 }, uColor: { value: new T.Color(0xa78bfa) }, uOpacity: { value: 1 }, uDash: { value: 0 } }, transparent: true, blending: T.AdditiveBlending, depthWrite: false, side: T.DoubleSide });
        const mesh = new T.Mesh(new T.BufferGeometry(), mat); mesh.userData.oid = w.id; mesh.frustumCulled = false; scene.add(mesh); w.mesh = mesh;
        // Picked through three small invisible spheres (both ends and the middle),
        // not the tube itself: testing every triangle of every tube on each
        // mouse move was the hover cost.
        w.picks = [0, 1, 2].map(() => { const pm = proxy(w, 9); scene.add(pm); return pm; });
        w.m1 = glowSprite(0xa78bfa, 16, .8); w.m2 = glowSprite(0xa78bfa, 16, .8); scene.add(w.m1, w.m2);
      }
      // in transit: streams of light between the Gateway and whatever is moving
      const TP = 60, tpos = new Float32Array(TP * 3);
      const tg = new T.BufferGeometry(); tg.setAttribute("position", new T.BufferAttribute(tpos, 3));
      G.transit = new T.Points(tg, new T.PointsMaterial({ size: 6, map: glowTex(), color: 0xcfe2ff, transparent: true, blending: T.AdditiveBlending, depthWrite: false })); G.transit.frustumCulled = false; scene.add(G.transit);
      G.beams = Array.from({ length: 6 }, () => { const l = new T.Line(new T.BufferGeometry().setFromPoints([new T.Vector3(), new T.Vector3()]), new T.LineBasicMaterial({ color: 0x4b8dff, transparent: true, opacity: .28, blending: T.AdditiveBlending, depthWrite: false })); l.frustumCulled = false; scene.add(l); return l; });
      G.tSeeds = Array.from({ length: TP }, (_, i) => ({ k: (i * .6180339) % 1, lane: i % 6 }));
      const mt = ringMarkTex(T);
      G.sel = new T.Sprite(new T.SpriteMaterial({ map: mt, color: 0x5b9bff, transparent: true, depthTest: false, depthWrite: false })); scene.add(G.sel);
      G.hov = new T.Sprite(new T.SpriteMaterial({ map: mt, color: 0x9cc2ff, transparent: true, opacity: .5, depthTest: false, depthWrite: false })); scene.add(G.hov);
      finishStyle(scene);
      buildPost(scene);
      lblsEl.innerHTML = ""; labels.clear();
      for (const o of objs.concat(worms)) { const d = document.createElement("div"); d.className = "sm-lbl" + (o.kind === "pod" || o.kind === "shuttle" || o.kind === "docks" ? " minor" : ""); lblsEl.appendChild(d); labels.set(o.id, d); }
      G.badge = document.createElement("div"); G.badge.className = "sm-lbl badge"; lblsEl.appendChild(G.badge);
      resize();
    }
    // After the scene is built: outlines (Cel, Ink chart), edge lines (Hologram),
    // and on paper nothing may add light, so glows become washes of colour.
    function finishStyle(scene) {
      const T = THREE;
      const meshes = []; scene.traverse((x) => { if (x.isMesh) meshes.push(x); });
      for (const m of meshes) { const mat = m.material; if (!mat || !mat.isMeshStandardMaterial || m.geometry.type === "SphereGeometry" || m.geometry.type === "RingGeometry") continue; edgeLines(m, 0x7fe3ff, mat.userData.dim ? .1 : .35); }
    }
    function buildPost(scene) {
      const T = THREE, r = G.renderer;
      if (G.composer) { G.composer.dispose(); if (G.bloom) G.bloom.dispose(); }
      // drawn into a multisampled target, so edges are smooth even with the glow on
      const rt = new T.WebGLRenderTarget(Math.max(1, viewW), Math.max(1, viewH), { type: T.HalfFloatType, samples: 4 });
      const composer = new T.EffectComposer(r, rt); composer.addPass(new T.RenderPass(scene, G.camera));
      const bloom = new T.UnrealBloomPass(new T.Vector2(512, 512), .42, .4, .72); composer.addPass(bloom);
      const fx = new T.ShaderPass(holoPass); composer.addPass(fx);
      composer.addPass(new T.OutputPass());
      r.toneMapping = T.ACESFilmicToneMapping;
      r.setClearColor(0x01060f, 1);
      Object.assign(G, { composer, bloom, fx });
    }
    let viewW = 0, viewH = 0;  // read once per resize, not every frame (a forced layout each time)
    function resize() {
      const w = sceneEl.clientWidth, h = sceneEl.clientHeight; viewW = w; viewH = h; if (!w || !h || !G.renderer || !G.composer) return;
      G.renderer.setSize(w, h, false); G.composer.setSize(w, h); if (G.bloom) G.bloom.setSize(Math.round(w * perf.bloomScale), Math.round(h * perf.bloomScale)); if (G.fx) G.fx.uniforms.uH.value = h;
      for (const m of G.starMats || []) m.uniforms.uPR.value = G.renderer.getPixelRatio(); G.camera.aspect = w / h; G.camera.updateProjectionMatrix();
    }

    // ---- per frame ----
    function wormCurve(w) {
      const T = THREE; const a = new T.Vector3(...worldPos(byId(w.from))), b = new T.Vector3(...worldPos(byId(w.to)));
      const m = a.clone().add(b).multiplyScalar(.5); m.y += 28 + a.distanceTo(b) * .2;
      return new T.QuadraticBezierCurve3(a, m, b);
    }
    function frame(t, dt) {
      const T = THREE, cam = G.camera, h = health(), rm = reduce.matches;
      frameN++;
      for (const m of G.starMats) m.uniforms.uTime.value = rm ? 0 : t;
      if (G.fx) G.fx.uniforms.uTime.value = rm ? 0 : t;
      const hc = (G.hc || (G.hc = new T.Color())).setHex(h.cls === "bad" ? 0xff4d4f : h.cls === "warn" ? 0xffb020 : 0x8fb8ff);
      const white = G.white || (G.white = new T.Color(0xffffff));
      const pulse = rm ? 1 : h.cls === "bad" ? .7 + .3 * Math.sin(t * 6) : .95 + .05 * Math.sin(t * .8);
      G.starMat.emissive.copy(hc); G.starMat.emissiveIntensity = 1.25 * pulse; G.core.material.color.copy(hc); G.core.material.opacity = .5 * pulse; G.sun.color.copy(hc).lerp(white, .6);
      G.rays.material.color.copy(hc); G.rays2.material.color.copy(hc);
      for (const m of [G.star, G.rays, G.rays2]) m.quaternion.copy(cam.quaternion);
      G.rays.rotateZ(rm ? 0 : t * .05); G.rays2.rotateZ(Math.PI / 4 - (rm ? 0 : t * .08)); G.star.rotateZ(rm ? 0 : Math.sin(t * .4) * .06);
      const moving = M.xfer > 0 || worms.some((w) => w.status === "running");
      for (let i = 0; i < G.NL; i++) { let b = .25; if (moving && !rm) { const k = ((i / G.NL - t * .25) % 1 + 1) % 1; b = .2 + Math.pow(Math.max(0, 1 - k * 6), 2) * 1.2 + (i % 6 === 0 ? .25 : 0); } else if (i % 6 === 0) b = .6;
        const c = h.cls === "bad" ? [1, .3, .3] : [.45, .65, 1]; G.lc.set([c[0] * b, c[1] * b, c[2] * b], i * 3); }
      G.lights.geometry.attributes.color.needsUpdate = true;
      const n = sections(), fc = M.disk.pct >= 100 ? 0xff4d4f : M.disk.pct >= 90 ? 0xffb020 : 0x2b7fff;
      G.sections.forEach((s, i) => { s.fill.visible = i < n; s.fill.material.emissive.setHex(fc); s.fill.material.color.setHex(fc).multiplyScalar(.5); });
      const acol = M.blocked ? 0xff4d4f : M.scanning ? 0xffb020 : 0x22c55e, ak = rm ? 1 : M.blocked ? .55 + .45 * Math.sin(t * 9) : M.scanning ? .55 + .45 * Math.sin(t * 6) : 1;
      G.doorMat.emissive.setHex(acol); G.doorMat.emissiveIntensity = 1.4 * ak;
      G.airInner.material.color.setHex(acol); G.airInner.material.opacity = (M.blocked || M.scanning) ? .9 * ak : 0; G.beacon.material.color.setHex(acol); G.beacon.material.opacity = (M.blocked || M.scanning) ? ak : .25;
      G.docks.forEach((d, i) => { const pod = objs.find((p) => p.kind === "pod" && !p.parent && p.dock === i); d.rimMat.emissive.setHex(pod ? 0x22c55e : 0x3b82f6); d.rimMat.emissiveIntensity = pod ? 1.3 : (.35 + (rm ? 0 : .25 * Math.sin(t * 2 + i))); });
      for (const o of objs) {
        if (o.kind === "pod") { o.g.position.set(...worldPos(o)); o.g.rotation.y = o.parent ? simT * .6 : -DOCK_A[o.dock || 0]; }
        else if (o.kind === "planet") { o.g.position.set(...worldPos(o)); if (o.on && !rm) o.ball.rotation.y += dt * .2;
          const tex = o.on ? o.texOn : o.texOff; if (o.ball.material.map !== tex) { o.ball.material.map = tex; o.ball.material.needsUpdate = true; }
          o.atmoMesh.visible = o.on; for (const x of o.extras) x.visible = o.on; if (o.clouds && o.on && !rm) o.clouds.rotation.y += dt * .26; if (o.ringMesh) o.ringMesh.material.opacity = o.on ? 1 : .45; }
        else if (o.kind === "shuttle") { o.g.position.set(...worldPos(o));
          if (o.on) { const a = o.phase + simT * o.speed + .05; o.g.lookAt(Math.cos(a) * o.orbit, Math.sin(a * 2) * 7, Math.sin(a) * o.orbit); o.g.rotateZ(-.35); } else o.g.lookAt(0, -16, 0);
          o.hull.material.color.setHex(o.on ? 0xe4ebff : 0x6b7280); o.eng.visible = o.on; if (o.on) o.eng.material.opacity = rm ? 1 : .75 + .25 * Math.sin(t * 20 + o.phase); }
        else if (o.kind === "star") { o.g.visible = layers.stars; o.line.visible = layers.stars && o.on; o.runner.visible = layers.stars && o.on;
          o.starMesh.quaternion.copy(cam.quaternion); o.starMesh.material.emissiveIntensity = o.on ? 1.8 : .25; o.glow.material.opacity = o.on ? .9 : .15;
          if (o.on) { const k = rm ? .5 : (t * .18 + (hash(o.id) % 10) / 10) % 1; o.runner.position.set(o.pos[0] * (1 - k), o.pos[1] * (1 - k), o.pos[2] * (1 - k)); } }
      }
      for (const w of worms) {
        const show = layers.wormholes;
        w.mesh.visible = w.m1.visible = w.m2.visible = show; if (!show) continue;
        for (const pm of w.picks) pm.visible = show;
        // The tube is rebuilt only when an end has moved noticeably, and at
        // most 4 times a second; the shader's flow is the visible motion
        //.
        const a = worldPos(byId(w.from)), b = worldPos(byId(w.to));
        const moved = !w.curve || Math.hypot(a[0] - w.curve.v0.x, a[1] - w.curve.v0.y, a[2] - w.curve.v0.z) > .75 || Math.hypot(b[0] - w.curve.v2.x, b[1] - w.curve.v2.y, b[2] - w.curve.v2.z) > .75;
        if (moved && (!w.curve || t - (w.builtAt || 0) > .25)) {
          const c = wormCurve(w); w.mesh.geometry.dispose(); w.mesh.geometry = new T.TubeGeometry(c, 40, 2.1, 10, false); w.m1.position.copy(c.v0); w.m2.position.copy(c.v2); w.curve = c; w.builtAt = t;
          w.picks[0].position.copy(c.v0); w.picks[1].position.copy(c.getPoint(.5)); w.picks[2].position.copy(c.v2);
        }
        const run = w.status === "running", bad = w.status === "failed", paused = w.status === "paused", sel = selected === w || hover === w;
        const col = bad ? 0xff5a5f : 0xa78bfa; const u = w.mesh.material.uniforms;
        u.uColor.value.setHex(col); u.uTime.value = rm ? 0 : t; u.uSpeed.value = run ? 1.4 : .25; u.uOpacity.value = (paused ? .3 : bad ? .8 : run ? 1.2 : .55) + (sel ? .35 : 0); u.uDash.value = bad || paused ? 1 : 0;
        for (const m of [w.m1, w.m2]) { m.material.color.setHex(col); m.material.opacity = run ? .95 : .45; m.scale.setScalar(run ? 20 : 13); }
      }
      // A phone sending files gets its own lane, flowing in to the Gateway
      const inbound = [...new Set((M.incoming || []).map((a) => objs.find((o) => o.id === a.from)).filter(Boolean))];
      const movers = [...new Set(inbound.concat(objs.filter((o) => (o.kind === "planet" || o.kind === "shuttle") && o.on)))], nIn = inbound.length;
      const pos = G.transit.geometry.attributes.position; const lanes = layers.transit && movers.length ? Math.min(M.xfer, 6) : 0;
      G.beams.forEach((b, i) => { b.visible = i < lanes; if (!b.visible) return; const p = worldPos(movers[i % movers.length]); const arr = b.geometry.attributes.position; arr.setXYZ(0, ...p); arr.setXYZ(1, 0, 0, 0); arr.needsUpdate = true; });
      G.tSeeds.forEach((s, i) => { if (s.lane >= lanes) { pos.setXYZ(i, 0, -9999, 0); return; } const p = worldPos(movers[s.lane % movers.length]); const k = rm ? s.k : (s.k + t * (.16 + M.xfer * .03)) % 1; const f = s.lane < nIn || s.lane % 3 !== 2 ? k : 1 - k; pos.setXYZ(i, p[0] * (1 - f), p[1] * (1 - f), p[2] * (1 - f)); });
      pos.needsUpdate = true;
      placeMarker(G.sel, selected, 1); placeMarker(G.hov, hover && hover !== selected ? hover : null, .55);
      const tgt = G.tgt || (G.tgt = new T.Vector3()), prev = G.prev || (G.prev = new T.Vector3());
      if (follow) tgt.set(...worldPos(follow)); else tgt.set(0, 0, 0);
      if (!camTween || camTween.kind === "dist") {  // a reset glides the target itself
        prev.copy(G.controls.target); G.controls.target.lerp(tgt, ease(dt, 3.3)); cam.position.add(prev.subVectors(G.controls.target, prev));
      }
      G.controls.autoRotate = autoSpin && !follow && !rm && !saverIdle;  // the saver's idle mode holds still
      placeLabels();
    }
    function objRadius(o) { return { gateway: 26, hold: 30, airlock: 14, docks: 26, planet: (o.r || 10) * 1.3, shuttle: 8, pod: (o.r || 4) * 2, star: 16 }[o.kind] || 10; }
    function placeMarker(sp, o, op) {
      if (!o) { sp.visible = false; return; }
      if (o.kind === "wormhole") { if (!o.curve || !layers.wormholes) { sp.visible = false; return; } sp.position.copy(o.curve.getPoint(.5)); sp.scale.setScalar(26); }
      else { sp.position.set(...worldPos(o)); sp.scale.setScalar(objRadius(o) * 2.4); }
      sp.visible = true; sp.material.opacity = op; sp.material.rotation = reduce.matches ? 0 : performance.now() / 2500;
    }
    const scr = { x: 0, y: 0, ok: false };
    function screenOf(p) { const v = G.v.set(p[0], p[1], p[2]).project(G.camera); scr.x = (v.x + 1) / 2 * viewW; scr.y = (1 - v.y) / 2 * viewH; scr.ok = v.z < 1 && v.z > -1; return scr; }
    function placeLabels() {
      const W = viewW, narrow = W < 560;
      for (const o of objs.concat(worms)) {
        const el = labels.get(o.id); if (!el) continue;
        let show = layers.labels && (o.kind !== "star" || layers.stars) && (!narrow || !el.classList.contains("minor"));
        if (o.kind === "wormhole") show = show && layers.wormholes && !!o.curve && (selected === o || hover === o || o.status === "failed");
        if (!show) { if (el._shown !== false) { el.style.display = "none"; el._shown = false; } continue; }
        let p;
        if (o.kind === "wormhole") { const qq = o.curve.getPoint(.5); p = [qq.x, qq.y + 8, qq.z]; } else { const w = worldPos(o); p = [w[0], w[1] - objRadius(o) * (o.kind === "gateway" ? .9 : .75), w[2]]; }
        const s = screenOf(p); if (!s.ok || s.x < -50 || s.x > W + 50) { if (el._shown !== false) { el.style.display = "none"; el._shown = false; } continue; }
        // sub-pixel and on the compositor, so names glide with their planets instead of stepping
        if (el._shown !== true) { el.style.display = ""; el._shown = true; }
        el.style.transform = `translate3d(${s.x.toFixed(1)}px, ${(s.y + 6).toFixed(1)}px, 0) translate(-50%, 0)`;
        if (el._sel !== (o === selected)) { el._sel = o === selected; el.classList.toggle("sel", el._sel); }
      }
      const b = G.badge; if (M.arrivals > 0 && layers.labels) { const s = screenOf([0, 40, 0]); b.style.display = ""; b.textContent = `${M.arrivals} in Arrivals`; b.style.transform = `translate(${Math.round(s.x)}px, ${Math.round(s.y)}px) translate(-50%, -50%)`; } else b.style.display = "none";
    }
    function labelText(o) {
      const pct = M.disk.pct;
      switch (o.kind) {
        case "gateway": return [o.name, "the Gateway", health().cls];
        case "hold": return ["Cargo hold", `${pct}% full`, pct >= 100 ? "bad" : pct >= 90 ? "warn" : ""];
        case "airlock": return ["Airlock", M.blocked ? `${M.blocked} held` : M.scanning ? "scanning…" : "clear", M.blocked ? "bad" : M.scanning ? "warn" : ""];
        case "docks": { const used = objs.filter((p) => p.kind === "pod" && !p.parent).length; return ["Docks", `${used} of 4 in use`, ""]; }
        case "planet": case "shuttle": return [o.name, o.sending ? "sending · " + o.sending : o.on ? "" : o.kind === "shuttle" ? "away · parked" : "offline", o.on ? "" : "off"];
        case "pod": return [o.name, "", ""];
        case "star": return [o.name, o.on ? o.sub : "not connected", o.on ? "" : "warn"];
        case "wormhole": return [o.name, o.status === "failed" ? "last run failed" : o.status === "running" ? "running" : o.status === "paused" ? "paused" : o.when, o.status === "failed" ? "bad" : ""];
      }
      return [o.name, "", ""];
    }
    function updateLabelTexts() {
      for (const o of objs.concat(worms)) { const el = labels.get(o.id); if (!el) continue; const [a, b, cls] = labelText(o); el.innerHTML = esc(a) + (b ? `<small>${esc(b)}</small>` : ""); el.classList.toggle("off", cls === "off"); el.classList.toggle("bad", cls === "bad"); el.classList.toggle("warn", cls === "warn"); }
    }

    // ---- panel, chips, list ----
    function statusCls(o) {
      if (o.kind === "wormhole") return o.status === "failed" ? "bad" : o.status === "paused" ? "" : "on";
      if (o.kind === "gateway") return health().cls || "on";
      if (o.kind === "hold") return M.disk.pct >= 100 ? "bad" : M.disk.pct >= 90 ? "warn" : "on";
      if (o.kind === "airlock") return M.blocked ? "bad" : M.scanning ? "warn" : "on";
      if (o.kind === "docks") return "on";
      return o.on ? "on" : "";
    }
    const btn = (act, txt, primary, arg = "") => `<button type="button" class="btn small${primary ? " primary" : ""}" data-sm-act="${act}" data-arg="${esc(arg)}">${esc(txt)}</button>`;
    function renderPanel() {
      const o = selected || byId("gate"), h = health(); let kind = "", state = "", body = "", acts = "";
      const st = (cls, txt) => `<span class="sm-state ${cls}">${esc(txt)}</span>`;
      const dl = (rows) => `<dl>${rows.filter(Boolean).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>`;
      switch (o.kind) {
        case "gateway": kind = "The Gateway · this hub"; state = st(h.cls || "on", h.cls ? (h.cls === "bad" ? "Problem" : "Warning") : "Normal");
          body = `<p>Your main computer. Everything else orbits it, and the station ring around it holds the Docks, the Airlock and the Cargo hold.</p>` + dl([["Systems", h.text], ["Arrivals", `${M.arrivals} new`], ["Wormholes", `${worms.length}`], ["Folders", `${M.hub.folders}`]]);
          acts = btn("browse", "Browse files", true, "hub") + btn("go", "Open Arrivals", false, "@inbox") + (M.here ? btn("page", "This computer", false, "computer") : ""); break;
        case "planet": kind = "Planet · linked computer"; state = st(o.on ? "on" : "off", o.on ? "Online" : "Offline");
          body = dl([["Shares", o.shares || "No folders yet"], ["Last seen", o.on ? "Now" : o.seen || "—"], ["Cargo pods", objs.filter((p) => p.parent === o.id).map((p) => p.name).join(", ") || "None"]]);
          acts = o.on ? btn("browse", "Browse files", true, o.id) + btn("page", "Devices", false, "devices") : btn("page", "Devices", true, "devices"); break;
        case "shuttle": kind = "Shuttle · phone or tablet"; state = st(o.on ? "on" : "off", o.on ? "Here" : "Away");
          body = `<p>${o.sending ? "Sending files to the Gateway now." : o.folders_on ? "Sharing its folders with the Gateway." : o.on ? "Flying: used in the last few minutes." : "Parked by the station: not used recently. It flies again when it's back."}</p>` + dl([...(o.sending ? [["Sending", o.sending]] : []), ...(o.link ? [["Its folders", o.folders_on ? o.folders : `${o.folders} (out of reach right now)`]] : []), ["Last used", o.seen || "—"], ["Wormholes", worms.filter((w) => w.from === o.id || w.to === o.id).map((w) => w.name).join(", ") || "None"]]);
          acts = (o.link && o.folders_on ? btn("browse", "Browse its folders", true, o.link) : "") + btn("page", "Devices", !(o.link && o.folders_on), "devices") + btn("page", "Pair a shuttle", false, "add-device"); break;
        case "hold": kind = "Cargo hold · disk space"; state = st(statusCls(o) === "on" ? "on" : statusCls(o), `${M.disk.pct}% full`);
          body = `<p>Ten sections on the station ring. Each lit section is a tenth of this hub's disk.</p>${typeof window.cargoRing === "function" ? `<div class="sm-cargo">${window.cargoRing((M.disk.pct || 0) / 100, 72)}</div>` : '<div class="sm-meter"><i></i></div>'}` + dl([["Sections", `${sections()} of 10 full`], ["Used", M.disk.usedText], ["Free", M.disk.freeText]]);
          acts = btn("page", "Open Cargo hold", true, "storage"); break;
        case "airlock": kind = "Airlock · virus check"; state = st(statusCls(o) === "on" ? "on" : statusCls(o), M.blocked ? "Held" : M.scanning ? "Scanning" : "Clear");
          body = `<p>Every file coming onto a computer waits in this chamber while it's checked for viruses. The doors glow amber while it scans and red when something is held back.</p>` + dl([["Held back", M.blocked ? `${M.blocked} file${M.blocked === 1 ? "" : "s"}` : "Nothing"], ["Scanner", M.scanner || "none found"]]);
          acts = btn("page", "Open Airlock", true, "landing"); break;
        case "docks": { const used = objs.filter((p) => p.kind === "pod" && !p.parent); kind = "Docks · drives on this hub"; state = st("on", `${used.length} of 4 in use`);
          body = `<p>Drives plugged into the Gateway dock here as Cargo pods. Empty ports glow faintly.</p><dl>${[0, 1, 2, 3].map((i) => { const p = used.find((x) => x.dock === i); return `<dt>Dock ${i + 1}</dt><dd>${p ? esc(`${p.name}${p.free ? ` · ${p.free} free` : ""}`) : "Empty"}</dd>`; }).join("")}</dl>`;
          acts = btn("page", "Open Cargo pods", true, "drives"); break; }
        case "pod": kind = "Cargo pod · external drive"; state = st("on", o.parent ? "Plugged in" : `Dock ${(o.dock || 0) + 1}`);
          body = dl([["Plugged into", o.parent ? (byId(o.parent) || {}).name : "the Gateway"], ["Size", o.cap || "—"], ["Free", o.free || "—"]]);
          acts = (o.share ? btn("go", "Browse", true, o.share) : "") + btn("page", "Cargo pods", !o.share, "drives"); break;
        case "star": kind = o.type === "cloud" ? "Star · cloud storage" : "Star · remote computer"; state = st(o.on ? "on" : "warn", o.on ? "Connected" : "Not connected");
          body = `<p>${o.type === "cloud" ? "A cloud account. Only the Gateway talks to it; your phones and computers never do." : "A computer that reaches the Gateway privately over its own tunnel."}</p>`;
          acts = (o.on && o.browse ? btn("browse", "Browse", true, o.id) : "") + btn("page", o.type === "cloud" ? "Stars (cloud)" : "Devices", !o.on, o.type === "cloud" ? "cloud" : "devices"); break;
        case "wormhole": kind = "Wormhole · automatic copies"; state = st(o.status === "failed" ? "bad" : o.status === "paused" ? "off" : "on", { idle: "Ready", running: "Running", failed: "Failed", paused: "Paused" }[o.status] || "Ready");
          body = `<p>${esc(o.rule || "")}</p>` + dl([["Runs", o.when || "—"], ["Last run", o.last || "—"]]);
          acts = btn("page", "Open Wormholes", true, "pipelines"); break;
      }
      const p = q(".sm-panel");
      setHTML(p, `<div class="sm-kind">${esc(kind)}</div><h3>${esc(o.name)} ${state}</h3>${body}<div class="sm-acts">${acts}</div>`
        + (M.log.length ? `<div class="sm-kind">Flight log</div><ul class="sm-log">${M.log.slice(0, 5).map((l) => `<li><time>${esc(l.t)}</time><span>${esc(l.msg)}</span></li>`).join("")}</ul>` : ""));
      const meter = p.querySelector(".sm-meter");
      if (meter) { meter.classList.toggle("warn", M.disk.pct >= 90 && M.disk.pct < 100); meter.classList.toggle("bad", M.disk.pct >= 100); meter.firstChild.style.width = clamp(M.disk.pct, 0, 100) + "%"; }
    }
    function refreshUI() {
      const h = health();
      const devs = objs.filter((o) => o.kind === "planet" || o.kind === "shuttle"), on = devs.filter((o) => o.on).length;
      const running = worms.filter((w) => w.status === "running").length, failed = worms.filter((w) => w.status === "failed").length;
      const stars = objs.filter((o) => o.kind === "star");
      const items = [
        { b: h.text, s: "Systems", c: h.cls, go: "page:storage" },
        { b: `${on} of ${devs.length} here`, s: "Planets and shuttles", go: "page:devices" },
        { b: M.xfer ? `${M.xfer} in transit` : "Nothing moving", s: "In transit", go: "page:transfers" },
        { b: `${M.disk.pct}% full`, s: `Cargo hold · ${M.disk.freeText} free`, c: M.disk.pct >= 100 ? "bad" : M.disk.pct >= 90 ? "warn" : "", go: "page:storage" },
        { b: M.blocked ? `${M.blocked} held` : "Clear", s: "Airlock", c: M.blocked ? "bad" : "", go: "page:landing" },
        { b: `${M.arrivals} new`, s: "Arrivals", go: "go:@inbox" },
        { b: failed ? `${failed} failed` : running ? `${running} running` : `${worms.length} ready`, s: "Wormholes", c: failed ? "bad" : "", go: "page:pipelines" },
      ];
      if (stars.length) items.push({ b: `${stars.filter((s) => s.on).length} of ${stars.length} connected`, s: "Stars", c: stars.some((s) => !s.on) ? "warn" : "", go: "page:cloud" });
      setHTML(q(".sm-chips"), items.map((i) => `<button type="button" class="sm-chip ${i.c || ""}" data-sm-chip="${esc(i.go)}"><b>${esc(i.b)}</b><span>${esc(i.s)}</span></button>`).join(""));
      setHTML(q(".sm-objlist"), objs.concat(worms).map((o) => `<button type="button" data-id="${esc(o.id)}" class="${statusCls(o)}" aria-current="${o === selected}"><i></i>${esc(o.name)}</button>`).join(""));
      // Screen readers hear about the Gateway's health only when it changes.
      if (lastHealth !== null && lastHealth !== h.text) q('[role="status"]').textContent = `${M.hub.name}: ${h.text}`;
      lastHealth = h.text;
      if (G.renderer) G.renderer.domElement.setAttribute("aria-label", `Starmap. ${M.hub.name}, the Gateway: ${h.text}. ${on} of ${devs.length} devices here, ${M.xfer} transfers, Cargo hold ${M.disk.pct}% full.`);
      if (G.renderer) updateLabelTexts();
      renderPanel();
    }
    function select(o) { selected = o; refreshUI(); }

    // ---- events ----
    root.addEventListener("click", (e) => {
      const ob = e.target.closest(".sm-objlist [data-id]"); if (ob) return select(byId(ob.dataset.id) || worms.find((w) => w.id === ob.dataset.id));
      const a = e.target.closest("[data-sm-act]"); if (a) return onAct(a.dataset.smAct, a.dataset.arg);
      const c = e.target.closest("[data-sm-chip]"); if (c) { const [k, v] = c.dataset.smChip.split(/:(.*)/); return onAct(k, v); }
      const t = e.target.closest("[data-sm]");
      if (t && G.renderer) {
        const k = t.dataset.sm;
        const dolly = (f) => { const cc = G.controls, d = G.camera.position.distanceTo(cc.target); const base = camTween && camTween.kind === "dist" ? camTween.d1 : d; glideDist(clamp(base * f, cc.minDistance, cc.maxDistance)); };
        if (k === "zin") dolly(.78);
        if (k === "zout") dolly(1.28);
        if (k === "reset") { follow = null; glideTo(new THREE.Vector3(-175, 150, 215), new THREE.Vector3(0, 0, 0)); }
        if (k === "saver") {
          saverPref = { auto: "on", on: "off", off: "auto" }[saverPref] || "auto";
          try { localStorage.setItem("smSaver", saverPref); } catch (err) { /* private mode */ }
          applySaver();
          const st = q('[role="status"]'); if (st) st.textContent = t.title;
        }
        if (k === "spin") { autoSpin = !autoSpin; try { localStorage.setItem("smSpin", autoSpin ? "1" : "0"); } catch (err) { /* private mode */ } t.setAttribute("aria-pressed", autoSpin); }
      }
      const l = e.target.closest("[data-layer]"); if (l) { const k = l.dataset.layer; layers[k] = !layers[k]; l.setAttribute("aria-pressed", layers[k]); }
    });
    q("[data-sm=spin]").setAttribute("aria-pressed", autoSpin);
    function pickAt(x, y) {
      if (!G.renderer) return null;
      const r = G.renderer.domElement.getBoundingClientRect(); const m = new THREE.Vector2((x - r.left) / r.width * 2 - 1, -((y - r.top) / r.height) * 2 + 1);
      G.ray.setFromCamera(m, G.camera);
      const find = (id) => byId(id) || worms.find((w) => w.id === id);
      const hits = G.ray.intersectObjects(pickables.filter((p) => { const ob = find(p.userData.oid); if (!ob) return false; if (ob.kind === "wormhole") return p.visible; if (ob.kind === "star") return layers.stars; return true; }), false);
      return hits.length ? find(hits[0].object.userData.oid) : null;
    }
    function wire() {
      const cvs = G.renderer.domElement, tip = q(".sm-tip");
      let downXY = null, lastClick = 0;
      cvs.addEventListener("pointerdown", (e) => { downXY = [e.clientX, e.clientY]; cvs.classList.add("drag"); camTween = null; });
      cvs.addEventListener("wheel", () => { camTween = null; }, { passive: true });
      cvs.addEventListener("pointerup", (e) => {
        cvs.classList.remove("drag");
        if (!downXY || Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 5) { downXY = null; return; } downXY = null;
        const o = pickAt(e.clientX, e.clientY); const now = performance.now();
        if (o) { if (now - lastClick < 380 && selected === o) { follow = o.kind === "wormhole" ? null : o; if (follow && G.camera.position.distanceTo(G.controls.target) > 260) glideDist(220); } select(o); }
        lastClick = now;
      });
      // Hover is picked once per drawn frame, from the last pointer position,
      // not on every pointermove.
      cvs.addEventListener("pointermove", (e) => {
        if (downXY) { tip.hidden = true; pointer = null; return; }
        pointer = { x: e.clientX, y: e.clientY };
      });
      cvs.addEventListener("pointerleave", () => { pointer = null; hover = null; tip.hidden = true; cvs.classList.remove("hot"); });
      hoverPick = () => {
        if (!pointer) return;
        const { x, y } = pointer; pointer = null;
        const o = pickAt(x, y); hover = o; cvs.classList.toggle("hot", !!o);
        const r = sceneEl.getBoundingClientRect();
        if (o) { const [, b] = labelText(o); const html = `<b>${esc(o.name)}</b>${b ? `<br>${esc(b)}` : ""}`; if (tip.innerHTML !== html) tip.innerHTML = html; tip.hidden = false; const tw = tip.offsetWidth; tip.style.left = clamp(x - r.left + 14, 4, r.width - tw - 4) + "px"; tip.style.top = clamp(y - r.top + 14, 4, r.height - 60) + "px"; } else tip.hidden = true;
      };
    }
    // Draw on every screen refresh up to 60 a second. The old fixed
    // 30-a-second cap landed on uneven refreshes (33, 50, 33 ms...), which is
    // what made the map judder. A 120/144 Hz screen draws every other refresh;
    // a computer that can't keep up steps down evenly to every other refresh.
    const covers = ["sheet", "dialog", "cmdk", "viewer"].map((id) => document.getElementById(id)).filter(Boolean);
    const covered = () => covers.some((e) => !e.hidden);
    let last = performance.now(), lastDraw = 0, every = 1, vsync = 16.7, skip = 0, slow = 0;
    function loop(now) {
      if (!alive) return;
      raf = requestAnimationFrame(loop);
      // Nothing to draw under a full-screen sheet, dialog, search or viewer,
      // and their frosted glass would otherwise re-blur the moving map every frame
      if (document.hidden || !root.isConnected || covered()) { last = now; lastDraw = 0; return; }
      const gap = now - (loop.prev || now); loop.prev = now;
      if (gap > 4 && gap < 60) vsync = vsync * .95 + gap * .05;
      const want = Math.max(1, Math.round(16.6 / vsync)) * every;  // refreshes per drawn frame
      if (++skip < want) return;
      saverIdle = false;
      if (saverOn()) {  // experimental: battery saver
        const busy = camTween || follow || (M && M.xfer) || worms.some((w) => w.status === "running");
        saverIdle = !busy && now - lastInput > 15000;
        if (lastDraw && now - lastDraw < (saverIdle ? 250 : 33) - 4) return;
      }
      skip = 0;
      lastDraw = now;
      const dt = Math.min(.1, (now - last) / 1000); last = now;
      if (!reduce.matches) simT += dt;
      const w0 = performance.now();
      hoverPick(); stepTween(now); G.controls.update(); frame(now / 1000, dt); G.composer.render();
      root._frames = (root._frames || 0) + 1;  // drawn frames (read by the battery-saver check)
      adapt(now, performance.now() - w0);
      // drawn frames arriving late for 2 s: halve the rate evenly (and back up after 10 s)
      slow = dt * 1000 > vsync * every * 1.6 ? slow + 1 : Math.max(0, slow - 1);
      if (every === 1 && slow > 90) { every = 2; slow = 0; loop.at = now; }
      else if (every === 2 && now - (loop.at || 0) > 10000 && perf.avg < 8) { every = 1; slow = 0; }
    }
    // Programmatic camera moves glide over 300 ms, ease-out; a
    // drag or the wheel takes over at once. Reduced motion: they jump.
    function glideTo(pos, target) {
      if (reduce.matches) { G.camera.position.copy(pos); G.controls.target.copy(target); camTween = null; return; }
      camTween = { kind: "abs", t0: performance.now(), p0: G.camera.position.clone(), p1: pos, q0: G.controls.target.clone(), q1: target };
    }
    function glideDist(d1) {
      const off = G.camera.position.clone().sub(G.controls.target);
      if (reduce.matches) { G.camera.position.copy(G.controls.target).add(off.setLength(d1)); camTween = null; return; }
      camTween = { kind: "dist", t0: performance.now(), d0: off.length(), d1 };
    }
    function stepTween(now) {
      if (!camTween) return;
      const dur = camTween.kind === "abs" ? 700 : 320, k = clamp((now - camTween.t0) / dur, 0, 1);
      const e = camTween.kind === "abs" ? (k < .5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2) : 1 - Math.pow(1 - k, 3);
      if (camTween.kind === "abs") { G.camera.position.lerpVectors(camTween.p0, camTween.p1, e); G.controls.target.lerpVectors(camTween.q0, camTween.q1, e); }
      else { const off = G.camera.position.clone().sub(G.controls.target); G.camera.position.copy(G.controls.target).add(off.setLength(camTween.d0 + (camTween.d1 - camTween.d0) * e)); }
      if (k >= 1) camTween = null;
    }
    // Weak graphics: if drawing a frame keeps taking more than
    // ~24 ms, quietly lower the pixel ratio to 1.5, then 1, then halve the
    // bloom's resolution. Nothing is shown or logged.
    function adapt(now, work) {
      perf.avg = perf.avg ? perf.avg * .9 + work * .1 : work;
      if (perf.avg <= 14) { perf.since = 0; return; }
      if (!perf.since) { perf.since = now; return; }
      if (now - perf.since < 3000 || perf.level >= 3) return;
      perf.level++; perf.since = 0; perf.avg = 0;
      const dpr = Math.min(2, devicePixelRatio || 1);
      if (perf.level === 1 && dpr > 1.5) G.renderer.setPixelRatio(1.5);
      else if (perf.level <= 2 && dpr > 1) { perf.level = 2; G.renderer.setPixelRatio(1); }
      else { perf.level = 3; perf.bloomScale = .5; }
      resize();
    }

    return {
      update(m) {
        M = m;
        const [o, w] = model(m);
        const nsig = JSON.stringify([o.map((x) => [x.id, x.kind, x.parent || "", x.dock]), w.map((x) => [x.id, x.from, x.to])]);
        if (nsig !== sig) {
          // keep phases and state of things that stay
          const old = new Map(objs.map((x) => [x.id, x]));
          for (const x of o) { const p = old.get(x.id); if (p && p.kind === x.kind && x.kind === "shuttle") { x.phase = p.phase; x.parkA = p.parkA; } }
          objs = o; worms = w; sig = nsig;
          byId = (id) => objs.find((x) => x.id === id) || null;
          if (selected) selected = byId(selected.id) || worms.find((x) => x.id === selected.id) || null;
          if (gl) { if (!G.renderer) { buildBase(); buildScene(); wire(); applySaver(); raf = requestAnimationFrame(loop); } else buildScene(); }
        } else {
          const nb = new Map(o.concat(w).map((x) => [x.id, x]));
          for (const x of objs.concat(worms)) { const n = nb.get(x.id); if (!n) continue; for (const k of ["name", "on", "shares", "seen", "sub", "status", "when", "last", "rule", "free", "cap", "share", "browse", "link", "folders", "folders_on", "sending"]) if (k in n) x[k] = n[k]; }
        }
        if (!gl && !q(".sm-nogl")) { sceneEl.insertAdjacentHTML("afterbegin", `<div class="sm-nogl">The 3D map needs WebGL, which this browser has turned off. Everything it would show is listed below.</div>`); for (const s of [".sm-tools", ".sm-layers", ".sm-hint", ".sm-styles"]) q(s).hidden = true; }
        refreshUI();
      },
      destroy() {
        alive = false; cancelAnimationFrame(raf);
        if (G.renderer) { G.renderer.dispose(); G.renderer.forceContextLoss && G.renderer.forceContextLoss(); }
      },
      get gl() { return gl; },
    };
  }
  window.Starmap = { mount };
})();
