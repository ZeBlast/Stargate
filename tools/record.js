// node record.js INFO_JSON OUT_DIR
// Drives the demo hub (demo_hub.py) in Chrome and records every read answer the app
// gets, so the website preview can replay them. Writes OUT_DIR/responses.json,
// OUT_DIR/suggested.json and OUT_DIR/files/{t,p,f}/<id>.
const { chromium } = require('playwright-core');
const fs = require('fs'), path = require('path');
const { demoKey } = require('../demo/demo-key.js');
const { browserPath } = require('./browsers');

const info = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const OUT = process.argv[3];
const SUGGESTED = ['sunset', 'flowers', 'mountains', 'lake', 'snow', 'night sky', 'beach', 'forest'];
// POSTs that only read. Everything else that isn't a GET changes something and is never recorded.
const READ_POST = new Set(['/api/thumbs', '/api/search', '/api/list', '/api/timeline', '/api/dirsize', '/api/check',
  '/api/meta', '/api/albums/get', '/api/thumbs/progress', '/api/activity', '/api/presence', '/api/collections',
  '/api/favs', '/api/opening', '/api/live/watch']);
const NO_RECORD = new Set(['/api/live', '/api/login', '/api/logout', '/ca.crt']);
const PAGES = ['activity', 'albums', 'computer', 'devices', 'drives', 'favourites', 'health', 'pipelines',
  'portals', 'storage', 'transfers', 'trash', 'cloud', 'drive', 'landing'];

const responses = {};
const ids = new Map();  // id -> kind, from every recorded answer
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => console.log('[record]', ...a);

function collectIds(v) {
  if (Array.isArray(v)) return v.forEach(collectIds);
  if (v && typeof v === 'object') {
    if (typeof v.id === 'string' && typeof v.kind === 'string' && !v.dir) ids.set(v.id, v.kind === 'photo' ? 'image' : v.kind);
    Object.values(v).forEach(collectIds);
  }
}

async function onResponse(res) {
  const req = res.request();
  const u = new URL(req.url());
  if (!u.pathname.startsWith('/api/') || NO_RECORD.has(u.pathname)) return;
  const m = req.method();
  if (m !== 'GET' && !(m === 'POST' && READ_POST.has(u.pathname))) return;
  if (u.pathname === '/api/thumbs') return;  // the preview answers these from the per-picture files
  let body;
  try { body = await res.body(); } catch { return; }
  const type = (res.headers()['content-type'] || '').includes('json') ? 'json' : 'text';
  let parsed = body.toString('utf8');
  if (type === 'json') { try { parsed = JSON.parse(parsed); } catch { return; } collectIds(parsed); }
  const key = demoKey(m, u.pathname + u.search, req.postData());
  // the first good answer wins; a later error doesn't replace it
  if (responses[key] && responses[key].status === 200 && res.status() !== 200) return;
  responses[key] = { status: res.status(), type, body: parsed };
}

async function openApp(b, opts = {}) {
  const ctx = await b.newContext({ ignoreHTTPSErrors: true, locale: 'en-US', colorScheme: 'dark',
    viewport: { width: 1440, height: 900 }, ...opts });
  const page = await ctx.newPage();
  page.on('response', onResponse);
  page.on('pageerror', (e) => log('page error:', e.message));
  await page.goto(info.base + '/');
  await sleep(1500);
  if (await page.$('#pin')) { await page.fill('#pin', info.pin); await page.keyboard.press('Enter'); await sleep(2500); }
  return { ctx, page };
}

async function api(page, p, body) {
  return page.evaluate(async ([p, body]) => {
    const r = await fetch(p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Stargate': '1' },
      body: JSON.stringify(body) } : {});
    return r.ok ? r.json() : null;
  }, [p, body]);
}

async function waitForSmart(page) {
  for (let i = 0; i < 120; i++) {
    const st = await api(page, '/api/storage');
    const n = st && JSON.stringify(st).match(/"photos":\s*(\d+)/);
    const done = n ? +n[1] : 0;
    if (i % 6 === 0) log('smart search has read', done, 'photos');
    if (done >= 70) return true;
    await sleep(5000);
  }
  log('smart search did not finish; searches will be name searches');
  return false;
}

async function walk(page, share) {
  const queue = [''];
  const seen = new Set();
  while (queue.length) {
    const dir = queue.shift();
    if (seen.has(dir)) continue;
    seen.add(dir);
    for (const view of ['grid', 'list']) {
      await page.evaluate(([s, d, v]) => { state.view = v; state.sort = 'date'; go(s, d); }, [share, dir, view]);
      await page.waitForSelector('#main .tile, #main .row, #main .empty', { timeout: 15000 }).catch(() => {});
      await sleep(1200);
    }
    const lst = await api(page, '/api/list', { share, path: dir });
    const entries = (lst && lst.entries) || [];
    for (const e of entries) if (e.dir) queue.push(dir ? dir + '/' + e.name : e.name);
    // the viewer: open the first item and arrow through the folder
    const files = entries.filter((e) => !e.dir);
    if (files.length) {
      await page.evaluate(() => { state.view = 'grid'; });
      await page.evaluate(([s, d]) => go(s, d), [share, dir]);
      await sleep(1200);
      const tile = await page.$('#main .tile:not(.icon-tile):not(.dir)');
      if (tile) {
        await tile.dblclick().catch(() => {});
        await sleep(1500);
        for (let i = 0; i < files.length; i++) { await page.keyboard.press('ArrowRight'); await sleep(500); }
        await page.keyboard.press('Escape');
        await sleep(600);
      }
    }
  }
  return seen.size;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch({ executablePath: browserPath('chrome'),
    args: ['--ignore-certificate-errors', '--lang=en-US', '--use-gl=angle', '--enable-webgl', '--ignore-gpu-blocklist'] });
  const { ctx, page } = await openApp(b);
  const smart = await waitForSmart(page);
  await page.evaluate(() => { location.hash = '#/'; });
  await sleep(4000);  // the starmap

  const shares = await api(page, '/api/shares');
  const all = shares.shares.map((s) => s.name);
  for (const l of shares.links || []) for (const s of l.shares || []) all.push(`@link:${l.id}:${s}`);
  for (const s of all) log(s, '→', await walk(page, s), 'folders');

  await page.evaluate(() => { location.hash = '#/timeline'; });
  await sleep(3000);
  for (let i = 0; i < 30; i++) { await page.mouse.wheel(0, 1500); await sleep(400); }
  await sleep(1500);

  for (const q of SUGGESTED) {
    await page.evaluate((q) => openSearch(q), q);
    await page.waitForSelector('#main .tile, #main .row, #main .empty', { timeout: 15000 }).catch(() => {});
    await sleep(2500);
  }
  for (const p of PAGES) {
    await page.evaluate((p) => { location.hash = '#/' + p; }, p);
    await sleep(1500);
  }

  // a phone
  const ph = await openApp(b, { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await ph.page.evaluate(() => { location.hash = '#/'; });
  await sleep(3000);
  await ph.page.evaluate(() => { location.hash = '#/timeline'; });
  await sleep(3000);
  await ph.ctx.close();

  // every picture any answer mentions: thumbnail, preview and original
  let saved = 0, bytes = 0;
  for (const [id, kind] of ids) {
    for (const k of ['t', 'p', 'f']) {
      if (k !== 'f' && kind !== 'image') continue;  // videos: the app makes its own poster
      const r = await ctx.request.get(`${info.base}/${k}/${encodeURIComponent(id)}`).catch(() => null);
      if (!r || r.status() !== 200) continue;
      if (k !== 'f' && !(r.headers()['content-type'] || '').startsWith('image/')) continue;
      const buf = await r.body();
      const dest = path.join(OUT, 'files', k, id);
      fs.mkdirSync(path.dirname(dest), { recursive: true });
      fs.writeFileSync(dest, buf);
      saved++; bytes += buf.length;
    }
  }
  fs.writeFileSync(path.join(OUT, 'responses.json'), JSON.stringify(responses));
  fs.writeFileSync(path.join(OUT, 'suggested.json'), JSON.stringify(SUGGESTED));
  log(Object.keys(responses).length, 'answers,', ids.size, 'items,', saved, 'files,', (bytes / 1e6).toFixed(1), 'MB, smart:', smart);
  await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
