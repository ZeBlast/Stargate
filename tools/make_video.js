// node make_video.js OUT.webm : a few seconds of drifting clouds over a sunset, drawn
// on a canvas in Chrome and recorded with MediaRecorder. Used by demo_hub.py.
const { chromium } = require('playwright-core');
const fs = require('fs'), path = require('path');
const { browserPath } = require('./browsers');

(async () => {
  const out = process.argv[2];
  fs.mkdirSync(path.dirname(out), { recursive: true });
  const b = await chromium.launch({ executablePath: browserPath('chrome') });
  const page = await b.newPage();
  const b64 = await page.evaluate(async () => {
    const W = 960, H = 540, SECS = 6;
    const c = document.createElement('canvas'); c.width = W; c.height = H; document.body.append(c);
    const g = c.getContext('2d');
    let seed = 3; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const clouds = Array.from({ length: 14 }, () => ({ x: rnd() * W, y: 40 + rnd() * 260, r: 40 + rnd() * 90, v: 12 + rnd() * 30 }));
    const draw = (t) => {
      const sky = g.createLinearGradient(0, 0, 0, H);
      sky.addColorStop(0, '#1e1446'); sky.addColorStop(0.55, '#aa3c6e'); sky.addColorStop(1, '#fa9f50');
      g.fillStyle = sky; g.fillRect(0, 0, W, H);
      g.fillStyle = 'rgba(255,220,160,0.9)'; g.beginPath(); g.arc(W * 0.7, H * 0.78, 60, 0, Math.PI * 2); g.fill();
      for (const k of clouds) {
        const x = ((k.x + k.v * t) % (W + 300)) - 150;
        g.fillStyle = 'rgba(255,235,245,0.35)';
        for (let i = 0; i < 4; i++) { g.beginPath(); g.arc(x + i * k.r * 0.6, k.y + (i % 2) * 10, k.r * (0.6 + 0.1 * i), 0, Math.PI * 2); g.fill(); }
      }
      g.fillStyle = '#140c24'; g.beginPath(); g.moveTo(0, H);
      for (let x = 0; x <= W; x += 40) g.lineTo(x, H - 70 - 40 * Math.sin(x / 130) - 20 * Math.sin(x / 47));
      g.lineTo(W, H); g.fill();
    };
    const rec = new MediaRecorder(c.captureStream(30), { mimeType: 'video/webm;codecs=vp8', videoBitsPerSecond: 1500000 });
    const parts = []; rec.ondataavailable = (e) => parts.push(e.data);
    const done = new Promise((r) => (rec.onstop = r));
    rec.start();
    const t0 = performance.now();
    await new Promise((resolve) => {
      const tick = () => { const t = (performance.now() - t0) / 1000; draw(t); if (t < SECS) requestAnimationFrame(tick); else resolve(); };
      tick();
    });
    rec.stop(); await done;
    const buf = new Uint8Array(await new Blob(parts, { type: 'video/webm' }).arrayBuffer());
    let s = ''; for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    return btoa(s);
  });
  fs.writeFileSync(out, Buffer.from(b64, 'base64'));
  console.log('wrote', out, fs.statSync(out).size, 'bytes');
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
