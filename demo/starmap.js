/* Starmap: the home screen's 3D map of everything Stargate connects.
   The Gateway (this hub) is the star in the middle, inside a station ring
   that holds the Cargo hold (disk space), the Airlock (virus check) and the
   Docks (drives plugged into the hub). Linked computers are planets, phones
   and tablets are shuttles, cloud accounts and remote computers are stars,
   pipelines are wormholes and copies in progress travel as light.
   Fed only by this hub's own API (app.js builds the model). three.js r187 is
   bundled in /vendor/three; nothing is loaded from anywhere else.
   One look: a chart first, a place second. Clear lines, a faint grid and a
   plate behind every name make it easy to read; dust, a dark mirroring sea and
   an aurora that shows how the hub is doing give it depth. */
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
  const STAR_POS = [[-330, 105, -280], [360, 85, -250], [-60, 150, -420], [420, 50, 160], [-420, 60, 120]];
  const SEA = -36;                         // the water's height; everything floats above it
  const HOME = [[-174, 88, 213], [0, 15, 0]];  // where the camera starts, and what it looks at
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

  // ---------------------------------------------------------------- stardust
  // Every kind of dust shares one point shader. `move` places a grain (and may
  // change its brightness k); the rest is the same for all: gathering when the
  // map opens, thinning out when a device goes away, a twinkle, light at the
  // rim of round things, soft discs out of focus, and a pulse of light.
  const dustVert = (move) => `attribute vec3 aN; attribute vec3 aCol; attribute vec4 aR;
    uniform float uTime, uPx, uH, uGather, uKeep, uFocus, uMir, uOn, uGain, uShell, uDrift, uSpread, uTintK; uniform vec3 uTint; uniform vec4 uPulse;
    varying vec3 vC; varying float vB;
    ${move}
    void main(){
      vec3 p = position, n = aN; float k = 1.0, ph = aR.y * 6.2832;
      move(p, n, k);
      float g = clamp(uGather * 1.6 - aR.z * 0.6, 0.0, 1.0); g = g * g * (3.0 - 2.0 * g);
      vec3 dir = normalize(n + vec3(sin(ph * 7.0), cos(ph * 5.0), sin(ph * 3.0)) * 0.9);
      p += dir * ((1.0 - g) * uSpread + (1.0 - uOn) * aR.z * uSpread * 0.12);
      p += vec3(sin(uTime * 0.7 + ph), cos(uTime * 0.6 + ph * 1.7), sin(uTime * 0.5 + ph * 2.3)) * uDrift;
      vec4 w = modelMatrix * vec4(p, 1.0), mv = viewMatrix * w; float d = max(-mv.z, 1.0);
      if (uShell > 0.5) { float f = dot(normalize(normalMatrix * n), normalize(-mv.xyz)), rim = pow(max(1.0 - abs(f), 0.0), 2.0); k *= f > 0.0 ? 0.34 + 1.3 * rim : 0.08 + 0.4 * rim; }
      k *= 0.74 + 0.26 * sin(uTime * (0.8 + 2.4 * fract(aR.y * 7.0)) + ph * 3.0);
      k *= 1.0 + 3.0 * step(0.985, fract(aR.y * 31.7));              // a few grains catch the light
      k *= mix(0.35, 1.0, uOn) * (0.15 + 0.85 * g);
      float wy = uMir > 0.5 ? 2.0 * (${SEA.toFixed(1)}) - w.y : w.y, age = uTime - uPulse.w, front = distance(vec3(w.x, wy, w.z), uPulse.xyz) - age * 95.0;
      if (age > 0.0 && age < 5.0) k += 1.5 * exp(-front * front / 110.0) * exp(-age * 1.0);
      float px = aR.x * uPx / d, coc = 0.006 * uH * abs(d - uFocus) / d, size = clamp(max(px, 1.25) + coc, 1.0, 64.0);
      k *= min(1.0, px / 1.25) * pow(max(px, 1.25) / size, 1.5);
      vB = smoothstep(2.0, 7.0, coc / max(px, 1.0));
      vC = mix(aCol, uTint * (0.35 + 0.9 * dot(aCol, vec3(0.3, 0.5, 0.2))), uTintK) * k * uGain;
      gl_Position = projectionMatrix * mv; gl_PointSize = size;
      if (aR.w > uKeep || k <= 0.002) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); gl_PointSize = 0.0; }
    }`;
  const dustFrag = `varying vec3 vC; varying float vB;
    void main(){ vec2 q = gl_PointCoord * 2.0 - 1.0; float r2 = dot(q, q); if (r2 > 1.0) discard; float r = sqrt(r2);
      float disc = (1.0 - smoothstep(0.78, 1.0, r)) * (0.55 + 0.5 * smoothstep(0.4, 0.95, r)) * 0.45;
      gl_FragColor = vec4(vC * mix(exp(-r2 * 4.0), disc, vB), 1.0); }`;
  const MOVE = {
    still: `void move(inout vec3 p, inout vec3 n, inout float k){}`,
    // sealed boxes filled with light up to a level
    fill: `uniform float uLevel; void move(inout vec3 p, inout vec3 n, inout float k){ float h = p.y / 7.0 + 0.5; k = h > uLevel ? 0.0 : 0.55 + 1.6 * smoothstep(uLevel - 0.12, uLevel, h) * step(uLevel, 0.999); }`,
    // position = (angle, angle round the tube, tube radius)
    ring: `uniform float uMove, uR; void move(inout vec3 p, inout vec3 n, inout float k){ float a = p.x + uTime * 0.018 * (1.0 + aR.z); vec3 o = vec3(cos(a), 0.0, sin(a)); n = o * cos(p.y) + vec3(0.0, sin(p.y), 0.0);
      float c = fract(a / 6.28318 - uTime * 0.22); k = 1.0 + uMove * 3.0 * pow(max(0.0, 1.0 - (1.0 - c) * 5.0), 2.0); p = o * uR + n * p.z; }`,
    // position = (how far in, scatter off the arm, height): two arms winding in to the Gateway
    disc: `uniform float uFlow; void move(inout vec3 p, inout vec3 n, inout float k){ float u = fract(p.x + uTime * uFlow * (0.6 + 0.8 * aR.z)); float r = mix(57.0, 13.0, u);
      float a = floor(aR.y * 2.0) * 3.14159 + log(r) * 2.6 + p.y - uTime * 0.12; k = smoothstep(0.0, 0.18, u) * (1.0 - smoothstep(0.82, 1.0, u)) * (0.5 + 0.9 * u); n = vec3(0.0, 1.0, 0.0); p = vec3(cos(a) * r, p.z * (0.3 + r * 0.02), sin(a) * r); }`,
    // position = (angle, off the line, height): bright where the planet has just been
    orbit: `uniform float uR, uIncl, uA; void move(inout vec3 p, inout vec3 n, inout float k){ float a = p.x, back = mod(uA - a, 6.28318); k = 0.20 + 1.9 * exp(-back * 2.1) * uOn; float r = uR + p.y; n = vec3(0.0, 1.0, 0.0); p = vec3(cos(a) * r, sin(a) * r * uIncl + p.z, sin(a) * r); }`,
    // position = (how far along, angle round, distance off): a curve of dust from uA over uM to uB
    stream: `uniform vec3 uA, uM, uB; uniform float uSpeed, uRad, uGaps; void move(inout vec3 p, inout vec3 n, inout float k){ float t = fract(p.x + uTime * uSpeed * (0.7 + 0.6 * aR.z)), q = 1.0 - t;
      vec3 c = uA * q * q + uM * 2.0 * q * t + uB * t * t, d = normalize((uM - uA) * q + (uB - uM) * t + vec3(1e-4)), s = normalize(cross(d, vec3(0.03, 1.0, 0.02))), e = cross(s, d);
      float a = p.y + t * 13.0 - uTime * 0.6; n = s * cos(a) + e * sin(a); float mouth = pow(abs(2.0 * t - 1.0), 7.0);
      k = min(1.0, min(t, q) * 14.0) * (1.0 + 1.2 * mouth); if (uGaps > 0.5) k *= step(0.42, fract(t * 9.0)); p = c + n * uRad * p.z * (0.55 + 2.6 * mouth); }`,
    // a falling star: position = (how far behind the head, two offsets)
    meteor: `uniform vec3 uA, uB; uniform float uHead; void move(inout vec3 p, inout vec3 n, inout float k){ float t = uHead - p.x * 0.42; k = t < 0.0 || t > 1.0 ? 0.0 : pow(1.0 - p.x, 2.4) * 5.0; n = vec3(0.0); p = mix(uA, uB, clamp(t, 0.0, 1.0)) + vec3(p.y, p.z, p.y) * (0.4 + p.x * 3.0); }`,
  };

  // The sky, drawn small and only a few times a second: the night's colours,
  // a band of far stars and the aurora. The dome shows it and the sea reflects it.
  const NOISE = `float h21(vec2 p){ p = fract(p * vec2(0.1031, 0.11369)); p += dot(p, p.yx + 33.33); return fract((p.x + p.y) * p.x); }
    float vn(vec2 p, float per){ vec2 i = floor(p), f = p - i; f = f * f * (3.0 - 2.0 * f); float a = mod(i.x, per), b = mod(i.x + 1.0, per); return mix(mix(h21(vec2(a, i.y)), h21(vec2(b, i.y)), f.x), mix(h21(vec2(a, i.y + 1.0)), h21(vec2(b, i.y + 1.0)), f.x), f.y); }`;
  const SKYUV = `vec2 skyUV(vec3 d){ return vec2(atan(d.z, d.x) * 0.15915494 + 0.5, sqrt(clamp(d.y, 0.0, 1.0))); }`;
  const flatVert = `varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }`;
  const skyFrag = `varying vec2 vUv; uniform float uTime, uAur; uniform vec3 uAurA, uAurB; ${NOISE}
    void main(){
      float y = vUv.y * vUv.y, az = vUv.x, a = (az - 0.5) * 6.2831853, h = sqrt(max(1.0 - y * y, 0.0)); vec3 d = vec3(cos(a) * h, y, sin(a) * h);
      vec3 c = mix(vec3(0.0016, 0.0040, 0.0135), vec3(0.0085, 0.0215, 0.0420), pow(1.0 - y, 7.0)) + vec3(0.007, 0.024, 0.036) * pow(1.0 - y, 60.0);
      float band = dot(d, normalize(vec3(0.35, 0.55, 0.76)));
      float n = vn(vec2(az * 14.0, y * 7.0), 14.0) * 0.6 + vn(vec2(az * 38.0, y * 19.0), 38.0) * 0.4;
      c += mix(vec3(0.016, 0.022, 0.042), vec3(0.036, 0.026, 0.020), n) * exp(-band * band * 16.0) * (0.35 + 1.2 * n) * smoothstep(0.0, 0.22, y);
      vec3 au = vec3(0.0);
      for (int i = 0; i < 3; i++) { float fi = float(i), s = 1.0 - 2.0 * mod(fi, 2.0);
        float base = 0.045 + 0.040 * fi + 0.022 * sin(a * 2.0 + fi * 2.1 + s * uTime * 0.05) + 0.012 * sin(a * 5.0 - uTime * 0.08 + fi) + 0.02 * vn(vec2(az * 9.0, uTime * 0.05 + fi * 7.0), 9.0);
        float e = y - base, wx = az * 150.0 + 4.0 * sin(a * 3.0 + uTime * 0.06 + fi) + 1.6 * sin(a * 11.0 - uTime * 0.10), folds = vn(vec2(wx, uTime * 0.16 + fi * 11.0), 150.0) * 0.55 + vn(vec2(wx * 3.0, uTime * 0.30 + fi * 5.0), 450.0) * 0.45, slow = vn(vec2(az * 6.0 + fi, uTime * 0.03 + fi * 5.0), 6.0);
        float up = smoothstep(-0.010, 0.010, e) * exp(-max(e, 0.0) * (13.0 - 2.5 * fi)), b = (0.12 + 2.1 * folds * folds * folds) * smoothstep(0.18, 0.72, slow);
        au += mix(uAurA, uAurB, smoothstep(0.0, 0.26, e)) * up * b * (0.95 - 0.2 * fi); }
      gl_FragColor = vec4(c + au * uAur * smoothstep(0.0, 0.05, y), 1.0); }`;
  const domeVert = `varying vec3 vD; void main(){ vD = position; vec4 p = projectionMatrix * mat4(mat3(viewMatrix)) * vec4(position, 1.0); gl_Position = p.xyww; gl_Position.z *= 0.99999; }`;
  const domeFrag = `varying vec3 vD; uniform sampler2D uSky; ${SKYUV} void main(){ gl_FragColor = vec4(texture2D(uSky, skyUV(normalize(vD))).rgb, 1.0); }`;

  // The sea: a flat sheet whose waves live only in its normals. Waves smaller
  // than a pixel aren't drawn; they widen the reflection instead, which keeps
  // the far water calm rather than noisy.
  const seaVert = `varying vec3 vW; void main(){ vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`;
  const seaFrag = `varying vec3 vW; uniform sampler2D uSky, uMirror; uniform vec2 uRes; uniform float uTime, uPix, uMirK; uniform vec3 uGate; uniform vec4 uRip[6]; ${SKYUV} ${NOISE}
    void main(){
      vec3 V = cameraPosition - vW; float dist = length(V); V /= dist; vec2 x = vW.xz; float foot = dist * uPix / max(V.y, 0.06);
      vec2 g = vec2(0.0), q = x + 5.0 * vec2(sin(x.y * 0.021 + uTime * 0.11), cos(x.x * 0.017 - uTime * 0.09)); float L = 71.0, A = 0.020, an = 0.5, lost = 0.0004;
      for (int i = 0; i < 9; i++) { float k = 6.28318 / L, fade = 1.0 - smoothstep(0.10, 0.42, foot / L); vec2 dr = vec2(cos(an), sin(an)); float s = k * dot(dr, q) + uTime * sqrt(7.0 * k), e = exp(sin(s) - 1.0);
        g += dr * A * 1.7 * e * cos(s) * fade; q -= dr * A * L * 0.10 * e * cos(s); lost += A * A * 0.4 * (1.0 - fade * fade); L *= 0.61; an += 2.23; A *= 1.02; }
      float glow = 0.0;
      for (int i = 0; i < 6; i++) { float age = uTime - uRip[i].z; if (uRip[i].w <= 0.0 || age < 0.0 || age > 7.0) continue;
        vec2 dv = x - uRip[i].xy; float r = length(dv) + 0.01, f = r - 26.0 * age, w = 5.0 + 5.0 * age, env = uRip[i].w * exp(-f * f / (w * w)) * exp(-age * 0.62) * smoothstep(0.0, 0.25, age);
        g += dv / r * sin(f * 0.62) * env * 0.16; float cr = 0.5 + 0.5 * cos(f * 0.62); glow += env * cr * cr * cr; }
      float rough = sqrt(lost); vec3 n = normalize(vec3(-g.x, 1.0, -g.y));
      float F = 0.03 + 0.97 * pow(1.0 - max(dot(n, V), 0.0), 5.0);
      vec3 r = reflect(-V, n); r = normalize(vec3(r.x, abs(r.y) + 0.004 + rough * 0.5, r.z));
      vec3 sky = texture2D(uSky, skyUV(r)).rgb * 0.5 + texture2D(uSky, skyUV(normalize(r + vec3(0.0, 0.06 + rough, 0.0)))).rgb * 0.5;
      // what floats above, mirrored: shifted by the waves and drawn out towards you
      vec2 fw = normalize(-V.xz), uv = gl_FragCoord.xy / uRes; float along = dot(g, fw), side = dot(g, vec2(-fw.y, fw.x)); uv += vec2(side * 0.10, -along * 0.34) * (0.35 + 0.65 * min(1.0, 300.0 / dist));
      float bl = 0.012 + rough * 0.34, lod = min(0.2 + rough * 9.0, 1.3), jt = h21(gl_FragCoord.xy + 0.5) - 0.5, jx = h21(gl_FragCoord.yx + 7.5) - 0.5; vec3 m = vec3(0.0); float ws = 0.0;
      for (int i = -4; i <= 4; i++) { float o = (float(i) + jt) / 4.0, ww = exp(-o * o * 1.8); m += textureLod(uMirror, uv + vec2((fract(jx + float(i) * 0.618) - 0.5) * 0.012, o * bl), lod).rgb * ww; ws += ww; }
      m /= ws;
      vec3 c = mix(vec3(0.0010, 0.0048, 0.0100), sky, F) + m * uMirK * (0.30 + 0.50 * F);
      // the Gateway's own light on the water: a soft pool, and glitter where a wave tips it at you
      float r2 = dot(x, x), hh = ${(-SEA).toFixed(1)}; float pool = hh * hh / (r2 + hh * hh); c += uGate * pool * pool * 0.022;
      vec3 H = normalize(normalize(vec3(0.0, 6.0, 0.0) - vW) + V); vec2 want = -H.xz / max(H.y, 0.05); float cell = max(foot * 1.6, 0.55); vec2 ci = floor(x / cell);
      vec2 jit = vec2(h21(ci + 3.7), h21(ci + 91.3)) - 0.5; float tw = 0.5 + 0.5 * sin(uTime * (1.5 + 3.0 * h21(ci + 17.0)) + 6.28 * h21(ci + 41.0)); vec2 dd = g + jit * 0.34 - want;
      float cd = length(fract(x / cell) - 0.5); c += uGate * exp(-dot(dd, dd) / 0.0022) * tw * tw * smoothstep(0.5, 0.05, cd) * 0.85 / (1.0 + r2 / 30000.0);
      c += (uGate * 0.4 + vec3(0.05, 0.34, 0.38)) * glow * 0.34;
      float fog = 1.0 - exp(-dist * dist / 2.6e6); c = mix(c, texture2D(uSky, skyUV(normalize(vec3(-V.x, 0.0, -V.z)))).rgb, fog * 0.8);
      gl_FragColor = vec4(c, 1.0); }`;

  // twinkling background stars
  const starVert = `attribute float aPh; attribute float aSz; uniform float uTime; uniform float uPR; varying vec3 vC;
    void main(){ float up = smoothstep(0.0, 0.10, (position.y - (${SEA.toFixed(1)})) / 2400.0); vC = color * (0.62 + 0.38 * sin(uTime * (0.5 + fract(aPh * 7.0) * 1.9) + aPh * 6.2832)) * up; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_PointSize = aSz * uPR; }`;
  const starFrag = `varying vec3 vC; void main(){ vec2 q = gl_PointCoord * 2.0 - 1.0; float r2 = dot(q, q); if (r2 > 1.0) discard; gl_FragColor = vec4(vC * exp(-r2 * 4.0), 1.0); }`;
  const atmoVert = `varying vec3 vN; varying vec3 vV; void main(){ vec4 mv = modelViewMatrix * vec4(position, 1.0); vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz); gl_Position = projectionMatrix * mv; }`;
  const atmoFrag = `uniform vec3 uColor; uniform float uOpacity; varying vec3 vN; varying vec3 vV; void main(){ float f = clamp(-dot(vN, vV) * 2.0, 0.0, 1.0); gl_FragColor = vec4(uColor, f * f * uOpacity); }`;
  // Solid parts are dark glass, lit at their edges; colour comes from what they show
  const GLASS_GLSL = `{ vec3 vv=normalize(vViewPosition); float fr=pow(max(1.0-abs(dot(normalize(normal),vv)),0.0),2.2), scan=0.90+0.10*sin(gl_FragCoord.y*1.7);
      float lum=dot(outgoingLight,vec3(0.299,0.587,0.114)); float e=clamp(max(max(totalEmissiveRadiance.r,totalEmissiveRadiance.g),totalEmissiveRadiance.b),0.0,1.0);
      vec3 tint=mix(mix(vec3(0.34,0.70,0.98),outgoingLight/max(lum,0.02)*0.5,GLASS_BODY),totalEmissiveRadiance/max(e,0.001),e*0.85);
      gl_FragColor=vec4(tint*(0.016+0.52*fr+0.18*lum+0.45*e)*scan*max(diffuseColor.a,0.4)*GLASS_DIM,1.0); }`;
  // The last touch, like a print: a little more contrast, cool shadows, a hint
  // of colour split at the edges, a soft vignette, and grain fine enough to
  // hide banding in the dark
  const filmPass = { uniforms: { tDiffuse: { value: null }, uTime: { value: 0 } },
    vertexShader: `varying vec2 vUv; void main(){ vUv=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0); }`,
    fragmentShader: `uniform sampler2D tDiffuse; uniform float uTime; varying vec2 vUv; float h(vec2 p){ vec3 q=fract(vec3(p.xyx)*0.1031); q+=dot(q,q.yzx+33.33); return fract((q.x+q.y)*q.z); }
      void main(){ vec2 d=vUv-0.5; float r=dot(d,d); vec2 o=d*r*0.010; vec3 c=vec3(texture2D(tDiffuse,vUv+o).r,texture2D(tDiffuse,vUv).g,texture2D(tDiffuse,vUv-o).b);
        c=mix(c,c*c*(3.0-2.0*c),0.22); float l=dot(c,vec3(0.2126,0.7152,0.0722)); c+=vec3(-0.004,0.002,0.012)*(1.0-l)*(1.0-l); c*=1.0-0.62*r;
        c+=(h(gl_FragCoord.xy+fract(uTime*7.13)*311.0)-0.5)*(0.022*(1.0-0.6*l)); gl_FragColor=vec4(c,1.0); }` };

  // Points spread evenly over a shape's surface: [x, y, z, nx, ny, nz, u, v] each
  function sampleGeo(T, geo, n, rnd) {
    const g = geo.index ? geo.toNonIndexed() : geo, P = g.attributes.position, N = g.attributes.normal, UVs = g.attributes.uv, tris = P.count / 3, cum = new Float32Array(tris);
    const a = new T.Vector3(), b = new T.Vector3(), c = new T.Vector3(); let sum = 0;
    for (let i = 0; i < tris; i++) { a.fromBufferAttribute(P, i * 3); b.fromBufferAttribute(P, i * 3 + 1).sub(a); c.fromBufferAttribute(P, i * 3 + 2).sub(a); sum += b.cross(c).length(); cum[i] = sum; }
    const out = [];
    for (let i = 0; i < n; i++) { const r = rnd() * sum; let lo = 0, hi = tris - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (cum[m] < r) lo = m + 1; else hi = m; }
      let u = rnd(), v = rnd(); if (u + v > 1) { u = 1 - u; v = 1 - v; } const w = 1 - u - v, at = (A, f) => A[f](lo * 3) * w + A[f](lo * 3 + 1) * u + A[f](lo * 3 + 2) * v;
      out.push([at(P, "getX"), at(P, "getY"), at(P, "getZ"), at(N, "getX"), at(N, "getY"), at(N, "getZ"), UVs ? at(UVs, "getX") : 0, UVs ? at(UVs, "getY") : 0]); }
    if (g !== geo) g.dispose();
    return out;
  }

  function webglOK() {
    try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") && window.THREE && THREE.OrbitControls && THREE.EffectComposer && THREE.OutputPass); } catch (e) { return false; }
  }

  // ---------------------------------------------------------------- the map
  function mount(root, opts = {}) {
    const onAct = opts.onAction || (() => {});
    try { localStorage.removeItem("smStyle"); } catch (e) { /* private mode */ }
    root.classList.add("starmap", "sm-chart"); if (opts.bare) root.classList.add("sm-bare");  // bare: just the picture, for the website's front page
    root.innerHTML = `<div class="sm-stage">
      <div class="sm-scene" tabindex="-1">
        <div class="sm-lbls"></div>
        <div class="sm-hint">Drag to orbit · scroll to zoom · click for details · touch the water</div>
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
    const saverOn = () => saverPref === "on" || !!opts.saver || (saverPref === "auto" && (phoneLike || onBattery || saveData));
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
    // shared by every dust material, so one write reaches them all
    const U = { uTime: { value: 0 }, uPx: { value: 800 }, uH: { value: 600 }, uGather: { value: reduce.matches ? 1 : 0 }, uKeep: { value: 1 }, uFocus: { value: 300 }, uMir: { value: 0 }, uPulse: { value: null } };
    const rich = phoneLike ? .55 : 1;  // how many grains to make at all
    let pickables = [], raf = 0, alive = true;
    const gl = webglOK();

    function model(m) {
      const o = [];
      o.push({ id: "gate", kind: "gateway", name: m.hub.name, on: true, r: 18 });
      o.push({ id: "hold", kind: "hold", name: "Cargo hold", on: true, r: 14 });
      o.push({ id: "airlock", kind: "airlock", name: "Airlock", on: true, r: 10 });
      o.push({ id: "docks", kind: "docks", name: "Docks", on: true, r: 10 });
      m.planets.forEach((p, i) => { const h = hash(p.id); o.push({ ...p, kind: "planet", orbit: 150 + i * 56, phase: (h % 628) / 100, speed: .05 / (1 + i * .35), r: 10 + (h % 6), tex: TEX[i % 3], incl: clamp(((h >> 4) % 17 - 8) / 100, -18 / (150 + i * 56), 18 / (150 + i * 56)), ring: i % 3 === 2, atmo: ATMO[i % ATMO.length], seed: 11 + (h % 97) }); });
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
    // Every lit surface is made here, as dark glass. The objects
    // keep their colour, emissive and opacity properties, which is what the
    // per-frame code changes.
    function std(p) {
      const T = THREE;
      // dim: structure that shouldn't glow; body: how much of its own colour shows
      const dim = p.dim ? .4 : 1, body = p.body || 0; p = { ...p }; delete p.dim; delete p.body;
      let m;
      m = new T.MeshStandardMaterial(p);
      Object.assign(m, { transparent: true, depthWrite: false, blending: T.AdditiveBlending, side: T.FrontSide });
      m.onBeforeCompile = (sh) => { sh.fragmentShader = "#define GLASS_DIM " + dim.toFixed(2) + "\n#define GLASS_BODY " + body.toFixed(2) + "\n" + sh.fragmentShader.replace("#include <opaque_fragment>", "#include <opaque_fragment>\n" + GLASS_GLSL); };
      m.customProgramCacheKey = () => "glass" + dim + "/" + body;
      m.userData.dim = dim < 1;
      return m;
    }
    // the edges of hard shapes
    function edgeLines(mesh, col, op) {
      const T = THREE; const l = new T.LineSegments(new T.EdgesGeometry(mesh.geometry, 28), new T.LineBasicMaterial({ color: col, transparent: true, opacity: op, blending: T.AdditiveBlending, depthWrite: false })); l.raycast = () => {}; mesh.add(l); return l;
    }
    // a globe of thin lines, and an orbit drawn as one
    function globeLines(r, col, op) {
      const T = THREE, pts = [], at = (la, lo) => pts.push(Math.cos(la) * Math.cos(lo) * r, Math.sin(la) * r, Math.cos(la) * Math.sin(lo) * r);
      for (let i = 1; i < 6; i++) for (let j = 0; j < 48; j++) { const la = -Math.PI / 2 + i * Math.PI / 6; at(la, j / 48 * 6.2832); at(la, (j + 1) / 48 * 6.2832); }
      for (let i = 0; i < 10; i++) for (let j = 0; j < 24; j++) { const lo = i / 10 * 6.2832; at(-Math.PI / 2 + j / 24 * Math.PI, lo); at(-Math.PI / 2 + (j + 1) / 24 * Math.PI, lo); }
      return thinLine(pts, col, op, true);
    }
    function thinLine(pts, col, op, pairs) {
      const T = THREE, g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(pts, 3));
      const l = new (pairs ? T.LineSegments : T.Line)(g, new T.LineBasicMaterial({ color: col, transparent: true, opacity: op, blending: T.AdditiveBlending, depthWrite: false })); l.raycast = () => {}; l.frustumCulled = false; return l;
    }
    function orbitLine(o) { const pts = []; for (let i = 0; i <= 200; i++) { const a = i / 200 * 6.2832; pts.push(Math.cos(a) * o.orbit, Math.sin(a) * o.orbit * o.incl, Math.sin(a) * o.orbit); } return thinLine(pts, 0x4fc3ee, .16); }
    // A cloud of grains. rows: [x, y, z, nx, ny, nz, r, g, b, size] each; what
    // the three position numbers mean is up to MOVE[kind].
    function dust(kind, rows, p = {}) {
      const T = THREE, n = rows.length, pos = new Float32Array(n * 3), nor = new Float32Array(n * 3), col = new Float32Array(n * 3), r4 = new Float32Array(n * 4);
      rows.forEach((r, i) => { pos.set([r[0], r[1], r[2]], i * 3); nor.set([r[3], r[4], r[5]], i * 3); col.set([r[6], r[7], r[8]], i * 3); r4.set([r[9], G.rnd(), G.rnd(), G.rnd()], i * 4); });
      const g = new T.BufferGeometry(); g.setAttribute("position", new T.BufferAttribute(pos, 3)); g.setAttribute("aN", new T.BufferAttribute(nor, 3)); g.setAttribute("aCol", new T.BufferAttribute(col, 3)); g.setAttribute("aR", new T.BufferAttribute(r4, 4));
      const own = { uOn: 1, uGain: 1, uShell: 0, uDrift: .12, uSpread: 60, uTintK: 0, uTint: new T.Color(1, 1, 1), ...p }, uniforms = { ...U };
      for (const k in own) uniforms[k] = { value: own[k] };
      const m = new T.Points(g, new T.ShaderMaterial({ vertexShader: dustVert(MOVE[kind]), fragmentShader: dustFrag, uniforms, transparent: true, depthWrite: false, blending: T.AdditiveBlending }));
      m.frustumCulled = false; m.raycast = () => {}; m.u = uniforms; return m;
    }
    // Grains over a shape. colour: [r, g, b] in light units, or a function of (u, v, row)
    function shellDust(geo, n, colour, size, p = {}) {
      const f = typeof colour === "function" ? colour : () => colour;
      return dust("still", sampleGeo(THREE, geo, Math.round(n * rich), G.rnd).map((q) => { const c = f(q[6], q[7], q), v = .55 + G.rnd() * .9; return [...q.slice(0, 6), c[0] * v, c[1] * v, c[2] * v, size * (.6 + G.rnd() * .9)]; }), { uShell: 1, uSpread: 34, ...p });
    }
    const streamRows = (n, c, size) => Array.from({ length: Math.round(n * rich) }, () => { const v = .4 + G.rnd() * 1.1; return [G.rnd(), G.rnd() * 6.2832, Math.sqrt(G.rnd()), 0, 1, 0, c[0] * v, c[1] * v, c[2] * v, size * (.5 + G.rnd())]; });
    function proxy(o, r) { const T = THREE; const m = new T.Mesh(new T.SphereGeometry(r, 8, 6), new T.MeshBasicMaterial({ visible: false })); m.userData.oid = o.id; pickables.push(m); return m; }

    // the starting place, further back on a tall, narrow screen so the station ring fits
    const homePos = () => { const a = (sceneEl.clientWidth || 16) / (sceneEl.clientHeight || 9), q = new THREE.Vector3(...HOME[1]); return new THREE.Vector3(...HOME[0]).sub(q).multiplyScalar(opts.distance || clamp(1.2 / a, 1, 1.7)).add(q); };
    function buildBase() {
      const T = THREE;
      const renderer = new T.WebGLRenderer({ antialias: false, powerPreference: "high-performance" });  // smoothing is done by the composer (MSAA)
      renderer.setPixelRatio(Math.min(2, devicePixelRatio || 1)); renderer.toneMapping = T.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
      G.aniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());
      renderer.domElement.className = "sm-canvas";
      sceneEl.prepend(renderer.domElement);
      const camera = new T.PerspectiveCamera(45, 1.6, 1, 6000);
      camera.position.copy(homePos());
      const controls = new T.OrbitControls(camera, renderer.domElement);
      Object.assign(controls, { enableDamping: true, dampingFactor: .05, minDistance: 80, maxDistance: 1100, enablePan: false, autoRotateSpeed: .35, rotateSpeed: .6, zoomSpeed: .8, maxPolarAngle: Math.PI * .488, enableZoom: !opts.bare });  // never under the water
      controls.target.set(...HOME[1]);
      if (opts.bare) renderer.domElement.style.touchAction = "pan-y";  // the page still scrolls
      Object.assign(G, { T, renderer, camera, controls, ray: new T.Raycaster(), v: new T.Vector3() });
      U.uPulse.value = new T.Vector4(0, 0, 0, -99);
      G.rip = Array.from({ length: 6 }, () => new T.Vector4(0, 0, -99, 0)); G.ripN = 0;
      buildEnv();
      new ResizeObserver(resize).observe(sceneEl);
    }
    // The sky and the mirror are drawn into textures of their own
    function buildEnv() {
      const T = THREE, half = { type: T.HalfFloatType, depthBuffer: false };
      G.skyRT = new T.WebGLRenderTarget(1024, 384, half); G.skyRT.texture.wrapS = T.RepeatWrapping;
      G.mirRT = new T.WebGLRenderTarget(8, 8, { type: T.HalfFloatType, generateMipmaps: true, minFilter: T.LinearMipmapLinearFilter });
      G.skyU = { uTime: U.uTime, uAur: { value: .5 }, uAurA: { value: new T.Color(.06, .80, .66) }, uAurB: { value: new T.Color(.34, .24, .95) } };
      G.skyScene = new T.Scene(); G.skyScene.add(new T.Mesh(new T.PlaneGeometry(2, 2), new T.ShaderMaterial({ vertexShader: flatVert, fragmentShader: skyFrag, uniforms: G.skyU, depthTest: false, depthWrite: false })));
      G.skyScene.children[0].frustumCulled = false; G.flatCam = new T.OrthographicCamera(-1, 1, 1, -1, 0, 1);
      G.dome = new T.Mesh(new T.SphereGeometry(10, 48, 24), new T.ShaderMaterial({ vertexShader: domeVert, fragmentShader: domeFrag, uniforms: { uSky: { value: G.skyRT.texture } }, side: T.BackSide, depthWrite: false }));
      G.dome.frustumCulled = false; G.dome.renderOrder = -10; G.dome.raycast = () => {};
      G.seaU = { uTime: U.uTime, uSky: { value: G.skyRT.texture }, uMirror: { value: G.mirRT.texture }, uRes: { value: new T.Vector2(1, 1) }, uPix: { value: .001 }, uMirK: { value: 1 }, uGate: { value: new T.Color(.4, .6, 1) }, uRip: { value: G.rip } };
      const plane = new T.CircleGeometry(4800, 64); plane.rotateX(-Math.PI / 2);
      G.sea = new T.Mesh(plane, new T.ShaderMaterial({ vertexShader: seaVert, fragmentShader: seaFrag, uniforms: G.seaU })); G.sea.position.y = SEA; G.sea.renderOrder = -9; G.sea.raycast = () => {};
    }
    // Before each frame: the sky now and then, and everything above the water
    // again upside down, so the sea can show its reflection.
    function drawEnv() {
      const r = G.renderer;
      if (!G.skyDrawn || frameN % 5 === 0) { r.setRenderTarget(G.skyRT); r.render(G.skyScene, G.flatCam); G.skyDrawn = true; }
      const mirror = perf.level < 3; G.seaU.uMirK.value = mirror ? .62 : 0;
      if (mirror && (!saverOn() || frameN % 2 === 0)) {
        const w = G.world, px = U.uPx.value, h = U.uH.value, vis = [G.dome, G.sea, G.env, G.sel, G.hov].map((o) => [o, o.visible]);
        vis.forEach(([o]) => { o.visible = false; });
        w.scale.y = -1; w.position.y = 2 * SEA; U.uMir.value = 1; U.uPx.value = px * G.mirRT.height / Math.max(1, h); U.uH.value = G.mirRT.height;
        r.setClearColor(0x000000, 0); r.setRenderTarget(G.mirRT); r.render(G.scene, G.camera); r.setClearColor(0x02040a, 1);
        w.scale.y = 1; w.position.y = 0; U.uMir.value = 0; U.uPx.value = px; U.uH.value = h;
        vis.forEach(([o, v]) => { o.visible = v; });
      }
      r.setRenderTarget(null);
    }
    function ripple(x, z, power = 1) { if (reduce.matches || !G.rip) return; G.rip[G.ripN++ % 6].set(x, z, U.uTime.value, power); }
    function pulse(p) { if (!reduce.matches && U.uPulse.value) U.uPulse.value.set(p[0], p[1], p[2], U.uTime.value); }
    function buildScene() {
      const T = THREE;
      if (G.scene) { G.scene.remove(G.dome, G.sea); G.scene.traverse((x) => { if (x.geometry) x.geometry.dispose(); if (x.material) [].concat(x.material).forEach((m) => { if (m.map && m.map !== G.glowTex) m.map.dispose(); if (m.uniforms && m.uniforms.tDiffuse) return; m.dispose(); }); }); }
      pickables = [];
      const scene = new T.Scene(); G.scene = scene;
      { let r = 11; G.rnd = () => (r = (r * 16807) % 2147483647) / 2147483647; }
      const rnd = G.rnd;
      // world: what the sea mirrors. env: what it doesn't.
      const world = G.world = new T.Group(), env = G.env = new T.Group(); scene.add(world, env, G.dome, G.sea);
      G.starMats = [];
      for (const [n, size, br, into] of [[3400, 2.4, .55, env], [260, 4.6, 1.5, env]]) {
        const pos = new Float32Array(n * 3), col = new Float32Array(n * 3), ph = new Float32Array(n), sz = new Float32Array(n);
        for (let i = 0; i < n; i++) { const u = .02 + rnd() * .98, a = rnd() * 6.2832, r = Math.sqrt(1 - u * u), d = 2400; pos.set([r * Math.cos(a) * d, u * d + SEA, r * Math.sin(a) * d], i * 3);
          const m = rnd(), b = (.12 + 1.1 * m * m * m) * br, warm = rnd(); col.set(warm > .86 ? [b, b * .80, b * .58] : warm > .5 ? [b * .92, b * .96, b] : [b * .62, b * .80, b], i * 3); ph[i] = rnd(); sz[i] = size * (.7 + .9 * m); }
        const g = new T.BufferGeometry(); g.setAttribute("position", new T.BufferAttribute(pos, 3)); g.setAttribute("color", new T.BufferAttribute(col, 3)); g.setAttribute("aPh", new T.BufferAttribute(ph, 1)); g.setAttribute("aSz", new T.BufferAttribute(sz, 1));
        const m = new T.ShaderMaterial({ vertexShader: starVert, fragmentShader: starFrag, vertexColors: true, uniforms: { uTime: U.uTime, uPR: { value: G.renderer.getPixelRatio() } }, transparent: true, depthWrite: false, blending: T.AdditiveBlending });
        G.starMats.push(m); const pts = new T.Points(g, m); pts.raycast = () => {}; into.add(pts);
      }
      // three.js now uses physical light units; these match the old look
      world.add(new T.AmbientLight(0x3a4466, .9 * Math.PI));
      world.add(new T.HemisphereLight(0x8aa4ff, 0x0a0c18, .25 * Math.PI));
      const sun = new T.PointLight(0xdfe9ff, 1.7 * Math.PI, 0, 0); world.add(sun); G.sun = sun;
      // a haze of loose grains over the water; the near ones blur into soft discs
      env.add(dust("still", Array.from({ length: Math.round(700 * rich) }, () => { const a = rnd() * 6.2832, r = 40 + Math.sqrt(rnd()) * 520, b = .10 + .35 * rnd() ** 3; return [Math.cos(a) * r, SEA + 4 + rnd() ** 2 * 170, Math.sin(a) * r, 0, 1, 0, b * .55, b * .9, b, .55 + rnd() * .7]; }), { uDrift: 5, uSpread: 20 }));
      // orbits: a line of dust, bright where the planet has just been
      for (const o of objs.filter((x) => x.kind === "planet")) { o.path = dust("orbit", Array.from({ length: Math.round(o.orbit * 13 * rich) }, () => { const b = .12 + rnd() * .38, w = rnd() * rnd(); return [rnd() * 6.2832, (rnd() - .5) * 5 * w, (rnd() - .5) * 2.4 * w, 0, 1, 0, b * .38, b * .82, b, .55 + rnd() * .5]; }), { uR: o.orbit, uIncl: o.incl, uA: 0, uSpread: 90 }); world.add(o.path, orbitLine(o)); }
      // a chart grid lying on the water
      { const grid = new T.PolarGridHelper(560, 16, 9, 128, 0x2a8fb5, 0x17566f); grid.position.y = SEA + .5; Object.assign(grid.material, { transparent: true, opacity: .10, blending: T.AdditiveBlending, depthWrite: false }); grid.raycast = () => {}; env.add(grid); }
      const gate = byId("gate");
      // the Gateway: a four-point star of light, with two arms of dust winding in to it
      const gw = new T.Group(); world.add(gw);
      const starGeo = new T.ExtrudeGeometry(starShape(T, gate.r, .17), { depth: 3, bevelEnabled: true, bevelThickness: 2.2, bevelSize: 1.6, bevelSegments: 4, curveSegments: 18 }); starGeo.center();
      const starMat = std({ color: 0xffffff, emissive: 0x8fb8ff, emissiveIntensity: 1, metalness: .2, roughness: .25, dim: true });
      const star = new T.Mesh(starGeo, starMat); gw.add(star);
      const rays = new T.Mesh(new T.ShapeGeometry(starShape(T, gate.r * 2.9, .025), 24), new T.MeshBasicMaterial({ color: 0x6fa0ff, transparent: true, opacity: .022, blending: T.AdditiveBlending, depthWrite: false, side: T.DoubleSide }));
      const rays2 = new T.Mesh(new T.ShapeGeometry(starShape(T, gate.r * 2, .1), 24), rays.material.clone()); rays2.material.opacity = .01;
      gw.add(rays, rays2);
      const core = glowSprite(0x9cc2ff, 60, .3); gw.add(core, glowSprite(0xffffff, 13, .8));
      const starDust = shellDust(starGeo, 5200, (u, v, q) => { const k = Math.hypot(q[0], q[1]) / gate.r, b = 1.1 - .75 * Math.min(1, k); return [b * .72, b * .88, b]; }, .5, { uShell: 0, uTintK: .55, uDrift: .22, uSpread: 90 });
      gw.add(starDust);
      const disc = dust("disc", Array.from({ length: Math.round(7600 * rich) }, () => { const b = .10 + rnd() ** 3 * .75, q = rnd(), g = (rnd() + rnd() + rnd() - 1.5) * .95; return [rnd(), g, (rnd() + rnd() - 1) * 1.6, 0, 1, 0, b * (.34 + .5 * q), b * .84, b, .34 + rnd() * .5]; }), { uFlow: .012, uSpread: 70, uTintK: .3 });
      world.add(disc);
      gw.add(proxy(gate, gate.r * 1.2));
      Object.assign(G, { star, starMat, rays, rays2, core, starDust, disc });
      // the station ring
      const metal = std({ color: 0x9aa6c2, metalness: .7, roughness: .45, dim: true });
      const darkMetal = std({ color: 0x5d6a88, metalness: .8, roughness: .45, dim: true });
      const ring = new T.Mesh(new T.TorusGeometry(RING, 2.4, 24, 220), metal); ring.rotation.x = Math.PI / 2; world.add(ring);
      const ring2 = new T.Mesh(new T.TorusGeometry(RING - 4.5, .8, 12, 200), darkMetal); ring2.rotation.x = Math.PI / 2; world.add(ring2);
      for (let i = 0; i < 4; i++) { const a = i * Math.PI / 2 + Math.PI / 4, len = RING - 22; const sp = new T.Mesh(new T.CylinderGeometry(.9, .9, len, 10), darkMetal); sp.position.set(Math.cos(a) * (22 + len / 2), 0, Math.sin(a) * (22 + len / 2)); sp.rotation.z = Math.PI / 2; sp.rotation.y = -a; world.add(sp); }
      G.ringDust = dust("ring", Array.from({ length: Math.round(9000 * rich) }, () => { const halo = rnd() < .22, b = halo ? .10 + rnd() * .14 : .16 + rnd() ** 2 * .6; return [rnd() * 6.2832, rnd() * 6.2832, halo ? 2.6 + rnd() * rnd() * 7 : 2.45, 0, 1, 0, b * .50, b * .86, b, .34 + rnd() * .42]; }), { uR: RING, uMove: 0, uShell: 1, uSpread: 70 }); world.add(G.ringDust);
      const ringProxy = new T.Mesh(new T.TorusGeometry(RING, 5, 6, 60), new T.MeshBasicMaterial({ visible: false })); ringProxy.rotation.x = Math.PI / 2; ringProxy.userData.oid = "gate"; pickables.push(ringProxy); world.add(ringProxy);
      const NL = 72, lp = new Float32Array(NL * 3), lc = new Float32Array(NL * 3);
      for (let i = 0; i < NL; i++) { const a = i / NL * 6.2832; lp.set([Math.cos(a) * (RING + 2.6), 1.2, Math.sin(a) * (RING + 2.6)], i * 3); }
      const lg = new T.BufferGeometry(); lg.setAttribute("position", new T.BufferAttribute(lp, 3)); lg.setAttribute("color", new T.BufferAttribute(lc, 3));
      const lights = new T.Points(lg, new T.PointsMaterial({ size: 3, map: glowTex(), vertexColors: true, transparent: true, opacity: .35, blending: T.AdditiveBlending, depthWrite: false })); world.add(lights);
      Object.assign(G, { lights, lc, NL });
      const placeOnRing = (obj, a, out, y = 0) => { obj.position.set(Math.cos(a) * (RING + out), y, Math.sin(a) * (RING + out)); obj.rotation.y = -a; };
      G.sections = HOLD_A.map((a) => {
        const g = new T.Group(); placeOnRing(g, a, 9);
        const shell = new T.Mesh(new T.BoxGeometry(9, 8.5, 11), std({ color: 0x9fb0d6, metalness: .6, roughness: .3, transparent: true, opacity: .22, depthWrite: false, dim: true }));
        const edges = new T.LineSegments(new T.EdgesGeometry(shell.geometry), new T.LineBasicMaterial({ color: 0x9fd4ff, transparent: true, opacity: .28, blending: T.AdditiveBlending, depthWrite: false }));
        const fill = dust("fill", Array.from({ length: Math.round(1300 * rich) }, () => { const b = .22 + rnd() ** 2 * .7; return [(rnd() - .5) * 7.8, (rnd() - .5) * 7, (rnd() - .5) * 9.8, 0, 1, 0, b, b, b, .55 + rnd() * .5]; }), { uLevel: 0, uGain: 2.4, uTintK: 1, uDrift: .16, uSpread: 40 });
        const arm = new T.Mesh(new T.BoxGeometry(6, 1.6, 1.6), darkMetal); arm.position.x = -6.5;
        g.add(fill, shell, edges, arm); g.rotation.y = -a; world.add(g);
        const pk = new T.Mesh(new T.BoxGeometry(10, 9, 12), new T.MeshBasicMaterial({ visible: false })); pk.userData.oid = "hold"; pickables.push(pk); g.add(pk);
        return { fill };
      });
      { const g = new T.Group(); placeOnRing(g, AIRLOCK_A, 12);
        const body = new T.Mesh(new T.CylinderGeometry(5.2, 5.2, 16, 40, 1, true), std({ color: 0xb8c2d8, metalness: .6, roughness: .4, side: T.DoubleSide, dim: true })); body.rotation.z = Math.PI / 2;
        const glass = new T.Mesh(new T.CylinderGeometry(4.9, 4.9, 15.6, 40), std({ color: 0x223355, metalness: .1, roughness: .1, transparent: true, opacity: .55 })); glass.rotation.z = Math.PI / 2;
        const doorMat = std({ color: 0x222233, emissive: 0x22c55e, emissiveIntensity: 1.4, dim: true });
        const d1 = new T.Mesh(new T.TorusGeometry(5.3, .9, 12, 40), doorMat); d1.rotation.y = Math.PI / 2; d1.position.x = -8;
        const d2 = d1.clone(); d2.position.x = 8;
        const hatch = new T.Mesh(new T.CircleGeometry(4.6, 32), std({ color: 0x8a96b2, metalness: .8, roughness: .35, side: T.DoubleSide })); hatch.rotation.y = Math.PI / 2; hatch.position.x = 8.1;
        const stripes = new T.Mesh(new T.CylinderGeometry(5.35, 5.35, 2, 40, 1, true), std({ color: 0xf5b301, metalness: .3, roughness: .5, side: T.DoubleSide })); stripes.rotation.z = Math.PI / 2; stripes.position.x = 4;
        const inner = glowSprite(0xffb020, 26, 0); const beacon = glowSprite(0xffb020, 14, 0); beacon.position.y = 7.5;
        const neck = new T.Mesh(new T.BoxGeometry(5, 2.2, 2.2), darkMetal); neck.position.x = -10;
        g.add(body, glass, stripes, d1, d2, hatch, inner, beacon, neck); g.rotation.y = -AIRLOCK_A; world.add(g);
        const tube = new T.CylinderGeometry(5.3, 5.3, 16, 40, 8, true); tube.rotateZ(Math.PI / 2); const door = new T.TorusGeometry(5.3, 1, 10, 40); door.rotateY(Math.PI / 2);
        G.airDust = shellDust(tube, 1500, [.24, .44, .54], .40); G.doorDust = [-8, 8].map((x) => { const d = shellDust(door, 460, [.42, .42, .42], .40, { uTintK: 1 }); d.position.x = x; return d; }); g.add(G.airDust, ...G.doorDust); tube.dispose(); door.dispose();
        const pk = new T.Mesh(new T.CylinderGeometry(6.5, 6.5, 20, 8), new T.MeshBasicMaterial({ visible: false })); pk.rotation.z = Math.PI / 2; pk.userData.oid = "airlock"; pickables.push(pk); g.add(pk);
        Object.assign(G, { doorMat, airInner: inner, beacon });
      }
      G.docks = DOCK_A.map((a) => {
        const g = new T.Group(); placeOnRing(g, a, 5);
        const port = new T.Mesh(new T.CylinderGeometry(2.6, 3.2, 7, 24), darkMetal); port.rotation.z = Math.PI / 2;
        const rimMat = std({ color: 0x111827, emissive: 0x3b82f6, emissiveIntensity: .6 });
        const rim = new T.Mesh(new T.TorusGeometry(2.7, .5, 10, 28), rimMat); rim.rotation.y = Math.PI / 2; rim.position.x = 3.6;
        g.add(port, rim); g.rotation.y = -a; world.add(g);
        const pk = new T.Mesh(new T.BoxGeometry(8, 7, 7), new T.MeshBasicMaterial({ visible: false })); pk.userData.oid = "docks"; pickables.push(pk); g.add(pk);
        return { rimMat };
      });
      // cargo pods (drives): rectangular boxes with lights
      for (const o of objs.filter((x) => x.kind === "pod")) {
        const g = new T.Group(); const w = o.r * 2;
        const box = new T.Mesh(new T.BoxGeometry(w * 1.3, w * .7, w * .8), std({ color: o.parent ? 0xe07b39 : 0xd9a441, metalness: .75, roughness: .3 }));
        const strip = new T.Mesh(new T.BoxGeometry(w * 1.32, w * .12, w * .2), std({ color: 0x000000, emissive: 0x4ade80, emissiveIntensity: 1.6 })); strip.position.y = w * .2; strip.position.z = w * .41;
        const strip2 = strip.clone(); strip2.position.z = -w * .41;
        g.add(box, strip, strip2, shellDust(box.geometry, 700, o.parent ? [.75, .42, .22] : [.72, .56, .24], .36, { uShell: 0, uGain: .7 }), proxy(o, o.r * 1.6)); world.add(g); o.g = g;
      }
      // planets: shaded spheres
      for (const o of objs.filter((x) => x.kind === "planet")) {
        const [cv, grey] = planetCanvas(o.tex, o.seed);
        o.texOn = ctex(cv); o.texOff = ctex(grey);
        const g = new T.Group(); world.add(g); o.g = g;
        // a dark body that hides what's behind it, its surface, and a skin of grains in its own colours
        g.add(new T.Mesh(new T.SphereGeometry(o.r * .985, 48, 32), new T.MeshBasicMaterial({ color: 0x01050b })));
        const ball = new T.Mesh(new T.SphereGeometry(o.r, 64, 48), std({ map: o.texOn, roughness: .85, metalness: 0, body: .85 })); ball.rotation.z = .35; g.add(ball); o.ball = ball;
        const px = cv.getContext("2d").getImageData(0, 0, cv.width, cv.height).data;
        o.skin = shellDust(new T.SphereGeometry(o.r * 1.012, 48, 32), 5200, (u, v) => { const i = (Math.min(cv.height - 1, Math.floor((1 - v) * cv.height)) * cv.width + Math.min(cv.width - 1, Math.floor(u * cv.width))) * 4, c = [0, 1, 2].map((k) => (px[i + k] / 255) ** 2.2), l = (c[0] + c[1] + c[2]) / 3; return c.map((x, k) => (l + (x - l) * 1.5) * .8 + [.02, .09, .12][k]); }, .40, { uTint: new T.Color(.55, .60, .70), uSpread: 46 }); ball.add(o.skin);
        o.mist = dust("still", Array.from({ length: Math.round(700 * rich) }, () => { const u = rnd() * 2 - 1, a = rnd() * 6.2832, q = Math.sqrt(1 - u * u), r = o.r * (1.05 + .5 * rnd() ** 2.5), b = .10 + .3 * rnd() ** 2, n = [q * Math.cos(a), u, q * Math.sin(a)]; return [n[0] * r, n[1] * r, n[2] * r, ...n, b * .4, b * .85, b, .42 + rnd() * .4]; }), { uDrift: .5, uSpread: 40 }); g.add(o.mist);
        const atmo = new T.Mesh(new T.SphereGeometry(o.r * 1.17, 48, 32), new T.ShaderMaterial({ vertexShader: atmoVert, fragmentShader: atmoFrag, uniforms: { uColor: { value: new T.Color(0x2fbfff) }, uOpacity: { value: .55 } }, transparent: true, blending: T.AdditiveBlending, side: T.BackSide, depthWrite: false }));
        g.add(atmo); o.atmoMesh = atmo; o.lines = globeLines(o.r * 1.015, 0x7fdcff, .20); ball.add(o.lines);
        if (o.ring) { const ri = 1.45, ro = 2.4; const rg = new T.Mesh(new T.RingGeometry(o.r * ri, o.r * ro, 128, 1), std({ map: ctex(bandRingTex(T, ri / ro, 1).image), transparent: true, side: T.DoubleSide, depthWrite: false, roughness: .9 })); rg.rotation.x = -Math.PI / 2 + .42; g.add(rg); o.ringMesh = rg; }
        g.add(proxy(o, o.r * 1.15));
      }
      // shuttles: triangular craft
      const shipGeo = (() => { const N = [0, 0, 11], L = [-7, -.8, -6], R = [7, -.8, -6], Tp = [0, 3.4, -5], B = [0, -1.6, -5];
        const tris = [N, L, Tp, N, Tp, R, N, R, B, N, B, L, L, B, Tp, R, Tp, B]; const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(tris.flat(), 3)); g.computeVertexNormals(); return g; })();
      for (const o of objs.filter((x) => x.kind === "shuttle")) {
        const g = new T.Group(); world.add(g); o.g = g; const k = o.r / 6;
        const hull = new T.Mesh(shipGeo, std({ color: 0xe4ebff, metalness: .55, roughness: .3, flatShading: true })); hull.scale.setScalar(k); g.add(hull); o.hull = hull;
        o.skin = shellDust(shipGeo, 900, [.62, .78, 1], .36, { uShell: 0, uGain: .8, uSpread: 40, uTint: new T.Color(.5, .55, .62) }); o.skin.scale.setScalar(k); g.add(o.skin);
        const fin = new T.Mesh(new T.BoxGeometry(.6, 2.2, 4), std({ color: 0x2b7fff, emissive: 0x1d4ed8, emissiveIntensity: .6 })); fin.position.set(0, 3.2 * k, -4 * k); fin.scale.setScalar(k); g.add(fin);
        o.wake = dust("orbit", Array.from({ length: Math.round(900 * rich) }, () => { const b = .15 + rnd() * .6; return [rnd() * 6.2832, (rnd() - .5) * 2.2, (rnd() - .5) * 2, 0, 1, 0, b * .45, b * .85, b, .4 + rnd() * .4]; }), { uR: o.orbit, uIncl: 0, uA: 0, uGain: 1, uSpread: 60 }); world.add(o.wake);
        const eng = glowSprite(0x7fb4ff, 14 * k, 1); eng.position.z = -7 * k; g.add(eng); o.eng = eng;
        g.add(proxy(o, 9 * k));
      }
      // stars: cloud storage and remote computers
      for (const o of objs.filter((x) => x.kind === "star")) {
        const g = new T.Group(); g.position.set(...o.pos); world.add(g); o.g = g;
        const m = new T.Mesh(new T.ExtrudeGeometry(starShape(T, o.r, .16), { depth: 1.5, bevelEnabled: true, bevelThickness: 1, bevelSize: .8, bevelSegments: 3 }), std({ color: 0xffffff, emissive: o.color, emissiveIntensity: 1.8 })); m.geometry.center(); g.add(m); o.starMesh = m;
        o.glow = glowSprite(o.color, 64, .6); g.add(o.glow);
        { const c = new T.Color(o.color); o.skin = dust("still", Array.from({ length: Math.round(1500 * rich) }, () => { const u = rnd() * 2 - 1, a = rnd() * 6.2832, q = Math.sqrt(1 - u * u), r = o.r * (.3 + 2.6 * rnd() ** 2.2), b = .2 + rnd() ** 2; const n = [q * Math.cos(a), u, q * Math.sin(a)]; return [n[0] * r, n[1] * r, n[2] * r, ...n, c.r * b, c.g * b, c.b * b, .7 + rnd() * .7]; }), { uDrift: .8, uSpread: 60 }); g.add(o.skin); } g.add(proxy(o, 16));
        { const c = new T.Color(o.color), a = new T.Vector3(...o.pos); o.line = dust("stream", streamRows(1500, [c.r * .7, c.g * .7, c.b * .7], .75), { uA: a, uM: a.clone().multiplyScalar(.5).setY(a.y * .5 + 26), uB: new T.Vector3(0, 0, 0), uSpeed: .035, uRad: 2.4, uGaps: 0, uSpread: 60 }); world.add(o.line); }
      }
      // wormholes (pipelines)
      for (const w of worms) {
        const mesh = dust("stream", streamRows(2600, [.55, .42, 1], .55), { uA: new T.Vector3(), uM: new T.Vector3(), uB: new T.Vector3(), uSpeed: .05, uRad: 3, uGaps: 0, uTintK: 0, uTint: new T.Color(1, .25, .25), uSpread: 60 });
        world.add(mesh); w.mesh = mesh; w.wire = thinLine(new Float32Array(41 * 3), 0xa78bfa, .5); world.add(w.wire);
        // Picked through three small invisible spheres (both ends and the middle),
        // not the tube itself: testing every triangle of every tube on each
        // mouse move was the hover cost.
        w.picks = [0, 1, 2].map(() => { const pm = proxy(w, 9); world.add(pm); return pm; });
        w.m1 = glowSprite(0xa78bfa, 16, .8); w.m2 = glowSprite(0xa78bfa, 16, .8); world.add(w.m1, w.m2);
      }
      // in transit: streams of light between the Gateway and whatever is moving
      G.beams = Array.from({ length: 6 }, () => { const b = dust("stream", streamRows(420, [.95, 1.1, 1.3], .7), { uA: new T.Vector3(), uM: new T.Vector3(), uB: new T.Vector3(), uSpeed: .22, uRad: 1.5, uGaps: 0, uSpread: 30 }); b.visible = false; world.add(b); return b; });
      // a new arrival falls to the Gateway as a shooting star
      G.meteor = dust("meteor", Array.from({ length: Math.round(700 * rich) }, () => [rnd() ** 1.6, (rnd() - .5) * 1.4, (rnd() - .5) * 1.4, 0, 1, 0, 1, .88, .66, .5 + rnd() * .7]), { uA: new T.Vector3(-260, 230, -300), uB: new T.Vector3(0, 0, 0), uHead: 0, uDrift: 0 }); G.meteor.visible = false; world.add(G.meteor);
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
    // After the scene is built: a thin line along the edges of the hard shapes
    function finishStyle(scene) {
      const T = THREE;
      const meshes = []; scene.traverse((x) => { if (x.isMesh) meshes.push(x); });
      for (const m of meshes) { const mat = m.material; if (!mat || !mat.isMeshStandardMaterial || m.geometry.type === "SphereGeometry" || m.geometry.type === "RingGeometry") continue; edgeLines(m, 0x9fd4ff, mat.userData.dim ? .07 : .20); }
    }
    function buildPost(scene) {
      const T = THREE, r = G.renderer;
      if (G.composer) { G.composer.dispose(); if (G.bloom) G.bloom.dispose(); }
      // drawn into a multisampled target, so edges are smooth even with the glow on
      const rt = new T.WebGLRenderTarget(Math.max(1, viewW), Math.max(1, viewH), { type: T.HalfFloatType, samples: 4 });
      const composer = new T.EffectComposer(r, rt); composer.addPass(new T.RenderPass(scene, G.camera));
      const bloom = new T.UnrealBloomPass(new T.Vector2(512, 512), .42, .72, .34); composer.addPass(bloom);
      composer.addPass(new T.OutputPass());
      const fx = new T.ShaderPass(filmPass); composer.addPass(fx);
      r.toneMapping = T.ACESFilmicToneMapping;
      r.setClearColor(0x02040a, 1);
      Object.assign(G, { composer, bloom, fx });
    }
    let viewW = 0, viewH = 0;  // read once per resize, not every frame (a forced layout each time)
    function resize() {
      const w = sceneEl.clientWidth, h = sceneEl.clientHeight; viewW = w; viewH = h; if (!w || !h || !G.renderer || !G.composer) return;
      G.renderer.setSize(w, h, false); G.composer.setPixelRatio(G.renderer.getPixelRatio()); G.composer.setSize(w, h); if (G.bloom) G.bloom.setSize(Math.round(w * perf.bloomScale), Math.round(h * perf.bloomScale));
      for (const m of G.starMats || []) m.uniforms.uPR.value = G.renderer.getPixelRatio(); G.camera.aspect = w / h;
      if (opts.offset) { const [ox, oy] = opts.offset(w, h); G.camera.setViewOffset(w, h, -ox * w, -oy * h, w, h); }
      G.camera.updateProjectionMatrix();
      const pr = G.renderer.getPixelRatio(), dh = h * pr, tan = Math.tan(G.camera.fov * Math.PI / 360), ms = perf.level >= 2 && !saverOn() ? .4 : .5;
      U.uH.value = dh; U.uPx.value = dh / (2 * tan); U.uKeep.value = saverOn() || perf.level >= 2 ? .42 : .6;  // enough grains to feel like light, few enough to keep the lines clear
      G.seaU.uRes.value.set(Math.floor(w * pr), Math.floor(h * pr)); G.seaU.uPix.value = 2 * tan / dh; G.mirRT.setSize(Math.max(8, Math.round(w * pr * ms)), Math.max(8, Math.round(dh * ms)));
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
      U.uTime.value = rm ? 0 : t; if (G.fx) G.fx.uniforms.uTime.value = rm ? 0 : t;
      U.uGather.value = rm ? 1 : Math.min(1, U.uGather.value + dt / 2.6);  // the map gathers out of the dark
      U.uFocus.value = cam.position.distanceTo(G.controls.target);
      const hc = (G.hc || (G.hc = new T.Color())).setHex(h.cls === "bad" ? 0xff4d4f : h.cls === "warn" ? 0xffb020 : 0x8fb8ff);
      const white = G.white || (G.white = new T.Color(0xffffff));
      const beat = rm ? 1 : h.cls === "bad" ? .7 + .3 * Math.sin(t * 6) : .95 + .05 * Math.sin(t * .8);
      G.starMat.emissive.copy(hc); G.starMat.emissiveIntensity = .8 * beat; G.core.material.color.copy(hc); G.core.material.opacity = .24 * beat; G.sun.color.copy(hc).lerp(white, .6);
      for (const d of [G.starDust, G.disc]) d.u.uTint.value.copy(hc);
      // the sky says how the hub is: green when all is well, amber for a warning, red for a problem
      const soft = rm ? 1 : ease(dt, .9), sky = h.cls === "bad" ? [1, .13, .10, .75, .08, .30, .85] : h.cls === "warn" ? [.95, .46, .08, .80, .22, .20, .70] : [.05, .76, .64, .22, .30, .95, .62];
      G.skyU.uAurA.value.lerp(G.ca || (G.ca = new T.Color()), 0); G.ca.setRGB(sky[0], sky[1], sky[2]); G.skyU.uAurA.value.lerp(G.ca, soft); G.ca.setRGB(sky[3], sky[4], sky[5]); G.skyU.uAurB.value.lerp(G.ca, soft); G.skyU.uAur.value += (sky[6] - G.skyU.uAur.value) * soft;
      G.seaU.uGate.value.copy(hc).multiplyScalar(.9 * beat);
      G.rays.material.color.copy(hc); G.rays2.material.color.copy(hc);
      for (const m of [G.star, G.starDust, G.rays, G.rays2]) m.quaternion.copy(cam.quaternion);
      G.rays.rotateZ(rm ? 0 : t * .05); G.rays2.rotateZ(Math.PI / 4 - (rm ? 0 : t * .08)); for (const m of [G.star, G.starDust]) m.rotateZ(rm ? 0 : Math.sin(t * .4) * .06);
      const moving = M.xfer > 0 || worms.some((w) => w.status === "running");
      G.ringDust.u.uMove.value += ((moving ? 1 : 0) - G.ringDust.u.uMove.value) * soft; G.disc.u.uGain.value = .85 + .5 * G.ringDust.u.uMove.value;
      for (let i = 0; i < G.NL; i++) { let b = .25; if (moving && !rm) { const k = ((i / G.NL - t * .25) % 1 + 1) % 1; b = .2 + Math.pow(Math.max(0, 1 - k * 6), 2) * 1.2 + (i % 6 === 0 ? .25 : 0); } else if (i % 6 === 0) b = .6;
        const c = h.cls === "bad" ? [1, .3, .3] : [.45, .65, 1]; G.lc.set([c[0] * b, c[1] * b, c[2] * b], i * 3); }
      G.lights.geometry.attributes.color.needsUpdate = true;
      const fc = M.disk.pct >= 100 ? 0xff4d4f : M.disk.pct >= 90 ? 0xffb020 : 0x2b7fff;
      // each section fills up with light, the last one only as far as it goes
      G.sections.forEach((s, i) => { const lv = clamp((M.disk.pct || 0) / 10 - i, 0, 1); s.fill.visible = lv > .005; s.fill.u.uLevel.value = lv; s.fill.u.uTint.value.setHex(fc); });
      const acol = M.blocked ? 0xff4d4f : M.scanning ? 0xffb020 : 0x22c55e, ak = rm ? 1 : M.blocked ? .55 + .45 * Math.sin(t * 9) : M.scanning ? .55 + .45 * Math.sin(t * 6) : 1;
      G.doorMat.emissive.setHex(acol); G.doorMat.emissiveIntensity = 1 * ak; for (const d of G.doorDust) { d.u.uTint.value.setHex(acol); d.u.uGain.value = .75 * ak; }
      G.airInner.material.color.setHex(acol); G.airInner.material.opacity = (M.blocked || M.scanning) ? .9 * ak  * .5 : 0; G.beacon.material.color.setHex(acol); G.beacon.material.opacity = (M.blocked || M.scanning) ? ak : .25;
      G.docks.forEach((d, i) => { const pod = objs.find((p) => p.kind === "pod" && !p.parent && p.dock === i); d.rimMat.emissive.setHex(pod ? 0x22c55e : 0x3b82f6); d.rimMat.emissiveIntensity = pod ? .7 : (.22 + (rm ? 0 : .14 * Math.sin(t * 2 + i))); });
      for (const o of objs) {
        if (o.kind === "pod") { o.g.position.set(...worldPos(o)); o.g.rotation.y = o.parent ? simT * .6 : -DOCK_A[o.dock || 0]; }
        else if (o.kind === "planet") { o.g.position.set(...worldPos(o)); if (o.on && !rm) o.ball.rotation.y += dt * .12;
          const tex = o.on ? o.texOn : o.texOff; if (o.ball.material.map !== tex) { o.ball.material.map = tex; o.ball.material.needsUpdate = true; }
          o.atmoMesh.visible = o.on; o.lines.material.opacity = o.on ? .20 : .10;
          // a computer that goes offline loosens and greys; it gathers again when it's back
          o.here = o.here === undefined || rm ? +!!o.on : o.here + ((o.on ? 1 : 0) - o.here) * ease(dt, 1.6);
          for (const d of [o.skin, o.mist, o.path]) d.u.uOn.value = o.here; o.skin.u.uTintK.value = 1 - o.here; o.path.u.uA.value = (o.phase + simT * o.speed) % 6.2832 + 6.2832; if (o.ringMesh) o.ringMesh.material.opacity = o.on ? 1 : .45; }
        else if (o.kind === "shuttle") { o.g.position.set(...worldPos(o));
          if (o.on) { const a = o.phase + simT * o.speed + .05; o.g.lookAt(Math.cos(a) * o.orbit, Math.sin(a * 2) * 7, Math.sin(a) * o.orbit); o.g.rotateZ(-.35); } else o.g.lookAt(0, -16, 0);
          o.hull.material.color.setHex(o.on ? 0xe4ebff : 0x6b7280); o.skin.u.uOn.value = o.on ? 1 : .15; o.skin.u.uTintK.value = o.on ? 0 : 1; o.wake.visible = o.on; if (o.on) o.wake.u.uA.value = (o.phase + simT * o.speed) % 6.2832 + 6.2832;
          o.eng.visible = o.on; if (o.on) o.eng.material.opacity = rm ? 1 : .75 + .25 * Math.sin(t * 20 + o.phase); }
        else if (o.kind === "star") { o.g.visible = layers.stars; o.line.visible = layers.stars && o.on; o.skin.u.uOn.value = o.on ? 1 : .1;
          o.starMesh.quaternion.copy(cam.quaternion); o.starMesh.material.emissiveIntensity = o.on ? .9 : .2; o.glow.material.opacity = o.on ? .5 : .1; }
      }
      for (const w of worms) {
        const show = layers.wormholes;
        w.mesh.visible = w.wire.visible = w.m1.visible = w.m2.visible = show; if (!show) continue;
        for (const pm of w.picks) pm.visible = show;
        const c = wormCurve(w), u = w.mesh.u; w.curve = c; u.uA.value.copy(c.v0); u.uM.value.copy(c.v1); u.uB.value.copy(c.v2);
        w.m1.position.copy(c.v0); w.m2.position.copy(c.v2); w.picks[0].position.copy(c.v0); w.picks[1].position.copy(c.getPoint(.5)); w.picks[2].position.copy(c.v2);
        { const at = w.wire.geometry.attributes.position; for (let i = 0; i <= 40; i++) { const q = c.getPoint(i / 40); at.setXYZ(i, q.x, q.y, q.z); } at.needsUpdate = true; }
        const run = w.status === "running", bad = w.status === "failed", paused = w.status === "paused", sel = selected === w || hover === w;
        const col = bad ? 0xff5a5f : 0xa78bfa;
        u.uSpeed.value = run ? .16 : .035; u.uGain.value = (paused ? .28 : bad ? .9 : run ? 1.35 : .6) + (sel ? .5 : 0); u.uGaps.value = bad || paused ? 1 : 0; u.uTintK.value = bad ? 1 : 0; w.wire.material.color.setHex(col); w.wire.material.opacity = (paused ? .15 : run ? .55 : .32) + (sel ? .3 : 0);
        for (const m of [w.m1, w.m2]) { m.material.color.setHex(col); m.material.opacity = run ? .7 : .28; m.scale.setScalar(run ? 22 : 15); }
      }
      // A phone sending files gets its own lane, flowing in to the Gateway
      const inbound = [...new Set((M.incoming || []).map((a) => objs.find((o) => o.id === a.from)).filter(Boolean))];
      const movers = [...new Set(inbound.concat(objs.filter((o) => (o.kind === "planet" || o.kind === "shuttle") && o.on)))], nIn = inbound.length;
      const lanes = layers.transit && movers.length ? Math.min(M.xfer, 6) : 0;
      G.beams.forEach((b, i) => { b.visible = i < lanes; if (!b.visible) return; const p = worldPos(movers[i % movers.length]), u = b.u, out = !(i < nIn || i % 3 !== 2);
        const [from, to] = out ? ["uB", "uA"] : ["uA", "uB"]; u[from].value.set(...p); u[to].value.set(0, 0, 0); u.uM.value.set(p[0] * .5, p[1] * .5 + 12 + (i % 3) * 7, p[2] * .5); u.uSpeed.value = .14 + M.xfer * .02; });
      if (G.fallT !== undefined) { const k = (t - G.fallT) / 1.5; G.meteor.visible = k < 1.45; G.meteor.u.uHead.value = k * k * (1.6 - .6 * Math.min(k, 1)); if (k >= 1 && !G.landed) { G.landed = true; ripple(0, 0, 1.5); pulse([0, 0, 0]); } if (k >= 1.45) G.fallT = undefined; }
      placeMarker(G.sel, selected, 1); placeMarker(G.hov, hover && hover !== selected ? hover : null, .55);
      const tgt = G.tgt || (G.tgt = new T.Vector3()), prev = G.prev || (G.prev = new T.Vector3());
      if (follow) tgt.set(...worldPos(follow)); else tgt.set(...HOME[1]);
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
      const W = viewW, narrow = W < 560, taken = [];
      // the most important names are placed first; a small one that would land on another waits
      const rank = (o) => (o === selected ? 0 : o === hover ? 1 : o.kind === "gateway" ? 2 : o.kind === "planet" || o.kind === "star" ? 3 : o.kind === "pod" || o.kind === "shuttle" ? 5 : 4);
      // and no name may cover somebody else's planet
      for (const o of objs) {
        if (o.kind !== "planet") continue;
        const w = worldPos(o), s = screenOf(w); if (!s.ok) continue;
        const r = o.r * viewH / (2 * Math.tan(G.camera.fov * Math.PI / 360) * Math.max(1, G.camera.position.distanceTo(G.v.set(w[0], w[1], w[2]))));
        taken.push([s.x, s.y - r, r, r * 2, o]);
      }
      for (const o of objs.concat(worms).sort((a, b) => rank(a) - rank(b))) {
        const el = labels.get(o.id); if (!el) continue;
        let show = layers.labels && (o.kind !== "star" || layers.stars) && (!narrow || !el.classList.contains("minor"));
        if (o.kind === "wormhole") show = show && layers.wormholes && !!o.curve && (selected === o || hover === o || o.status === "failed");
        if (!show) { if (el._shown !== false) { el.style.display = "none"; el._shown = false; } continue; }
        let p;
        if (o.kind === "wormhole") { const qq = o.curve.getPoint(.5); p = [qq.x, qq.y + 8, qq.z]; } else { const w = worldPos(o); p = [w[0], w[1] + (o.kind === "gateway" ? 46 : o.kind === "hold" ? 32 : -objRadius(o) * .75), w[2]]; }
        const s = screenOf(p); if (!s.ok || s.x < -50 || s.x > W + 50) { if (el._shown !== false) { el.style.display = "none"; el._shown = false; } continue; }
        const hw = (el._w || (el._w = el.offsetWidth || 90)) / 2, hh = el._h || (el._h = el.offsetHeight || 30);
        const hits = (y) => taken.some((b) => b[4] !== o && Math.abs(b[0] - s.x) < b[2] + hw + 3 && y < b[1] + b[3] + 3 && y + hh > b[1] - 3), low = viewH - (narrow ? 58 : 50) - hh;
        const y0 = Math.min(s.y, low), y = (o.kind === "gateway" ? [0, -hh * .6, -hh * 1.3, -hh * 2] : [0, hh * .6, -hh * .6, hh * 1.2, -hh * 1.3, hh * 1.8, hh * 2.4]).map((d) => Math.min(y0 + d, low)).find((v) => !hits(v));
        if ((y === undefined && rank(o) > 1) || s.y > viewH + 20) { if (el._shown !== false) { el.style.display = "none"; el._shown = false; } continue; }
        s.y = y === undefined ? y0 : y;
        taken.push([s.x, s.y, hw, hh]);
        // sub-pixel and on the compositor, so names glide with their planets instead of stepping
        if (el._shown !== true) { el.style.display = ""; el._shown = true; }
        el.style.transform = `translate3d(${s.x.toFixed(1)}px, ${(s.y + 6).toFixed(1)}px, 0) translate(-50%, 0)`;
        if (el._sel !== (o === selected)) { el._sel = o === selected; el.classList.toggle("sel", el._sel); }
      }
      const b = G.badge; if (M.arrivals > 0 && layers.labels) { const s = screenOf([0, 58, 0]); b.style.display = ""; b.textContent = `${M.arrivals} in Arrivals`; b.style.transform = `translate(${Math.round(s.x)}px, ${Math.round(s.y)}px) translate(-50%, -50%)`; } else b.style.display = "none";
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
      for (const o of objs.concat(worms)) { const el = labels.get(o.id); if (!el) continue; const [a, b, cls] = labelText(o); el._w = el._h = 0; el.innerHTML = esc(a) + (b ? `<small>${esc(b)}</small>` : ""); el.classList.toggle("off", cls === "off"); el.classList.toggle("bad", cls === "bad"); el.classList.toggle("warn", cls === "warn"); }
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
    // choosing something sends a ring of light out from it, over the water and through the dust
    function select(o) { selected = o; if (o && G.renderer) { const p = o.kind === "wormhole" ? (o.curve ? o.curve.getPoint(.5).toArray() : [0, 0, 0]) : worldPos(o); pulse(p); ripple(p[0], p[2], .8); } refreshUI(); }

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
        if (k === "reset") { follow = null; glideTo(homePos(), new THREE.Vector3(...HOME[1])); }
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
      cvs.addEventListener("pointerdown", (e) => { sceneEl.classList.add("touched"); downXY = [e.clientX, e.clientY]; cvs.classList.add("drag"); camTween = null; });
      cvs.addEventListener("wheel", () => { camTween = null; }, { passive: true });
      cvs.addEventListener("pointerup", (e) => {
        cvs.classList.remove("drag");
        if (!downXY || Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]) > 5) { downXY = null; return; } downXY = null;
        const o = pickAt(e.clientX, e.clientY); const now = performance.now();
        if (o) { if (now - lastClick < 380 && selected === o) { follow = o.kind === "wormhole" ? null : o; if (follow && G.camera.position.distanceTo(G.controls.target) > 260) glideDist(220); } select(o); }
        else {  // the water: a ripple where it was touched
          const ray = G.ray.ray, k = (SEA - ray.origin.y) / ray.direction.y;
          if (k > 0 && k < 1500) { const x = ray.origin.x + ray.direction.x * k, z = ray.origin.z + ray.direction.z * k; ripple(x, z, 1.2); pulse([x, SEA, z]); }
        }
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
      hoverPick(); stepTween(now); G.controls.update(); frame(now / 1000, dt); drawEnv(); G.composer.render();
      root._frames = (root._frames || 0) + 1;  // drawn frames (read by the battery-saver check)
      adapt(now, performance.now() - w0);
      // drawn frames arriving late for 2 s: halve the rate evenly (and back up after 10 s)
      slow = dt * 1000 > vsync * every * 1.6 ? slow + 1 : Math.max(0, slow - 1);
      // (a slow graphics card shows up here: first lower the quality, then the rate)
      if (every === 1 && slow > 90) { slow = 0; if (perf.level < 3) lower(); else { every = 2; loop.at = now; } }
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
    // ~24 ms, or frames keep arriving late, quietly lower the pixel ratio to 1.5,
    // then 1 with fewer grains, then halve the bloom's resolution and leave the
    // reflections off the water. Nothing is shown or logged.
    function adapt(now, work) {
      perf.avg = perf.avg ? perf.avg * .9 + work * .1 : work;
      if (perf.avg <= 14) { perf.since = 0; return; }
      if (!perf.since) { perf.since = now; return; }
      if (now - perf.since < 3000 || perf.level >= 3) return;
      perf.since = 0; perf.avg = 0; lower();
    }
    function lower() {
      perf.level++;
      const dpr = Math.min(2, devicePixelRatio || 1);
      if (perf.level === 1 && dpr <= 1.5) perf.level = 2;
      if (perf.level === 1) G.renderer.setPixelRatio(1.5); else if (perf.level === 2) G.renderer.setPixelRatio(1); else perf.bloomScale = .5;
      if (saverOn()) G.renderer.setPixelRatio(Math.min(1, dpr));
      resize();
    }

    return {
      update(m) {
        if (M && m.arrivals > M.arrivals && G.renderer && !reduce.matches) { G.fallT = performance.now() / 1000; G.landed = false; }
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
        if (!gl && !q(".sm-nogl")) { sceneEl.insertAdjacentHTML("afterbegin", `<div class="sm-nogl">The 3D map needs WebGL, which this browser has turned off. Everything it would show is listed below.</div>`); for (const s of [".sm-tools", ".sm-layers", ".sm-hint"]) q(s).hidden = true; }
        refreshUI();
      },
      destroy() {
        alive = false; cancelAnimationFrame(raf);
        if (G.renderer) { for (const rt of [G.skyRT, G.mirRT]) rt.dispose(); G.renderer.dispose(); G.renderer.forceContextLoss && G.renderer.forceContextLoss(); }
      },
      get gl() { return gl; },
    };
  }
  window.Starmap = { mount };
})();
