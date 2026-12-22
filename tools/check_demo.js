// node tools/check_demo.js [chrome|edge] : checks the preview at http://127.0.0.1:8099/Stargate/demo/
// (start tools/serve.py first). Prints one line per check and exits non-zero if any fails.
const { chromium } = require('playwright-core');
const { browserPath } = require('./browsers');

const BASE = 'http://127.0.0.1:8099/Stargate/demo/';
const NOTICE = 'This is a preview. Run your own hub to do this.';
const BANNER = 'Preview with example pictures. Nothing here touches your files.';
const FALLBACK = 'In the preview, only the suggested searches look inside photos.';
const which = process.argv[2] || 'chrome';
let failed = 0;
const say = (ok, what, extra = '') => { if (!ok) failed++; console.log(`${ok ? 'PASS' : 'FAIL'}  ${what}${extra ? '  (' + extra + ')' : ''}`); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function open(b, opts = {}) {
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', ...opts });
  const page = await ctx.newPage();
  const errors = [], foreign = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('request', (r) => { const u = new URL(r.url()); if (!['127.0.0.1:8099'].includes(u.host) && !['blob:', 'data:'].includes(u.protocol)) foreign.push(r.url()); });
  await page.goto(BASE);
  return { ctx, page, errors, foreign };
}
const notices = (page) => page.evaluate((t) => [...document.querySelectorAll('.toast')].filter((e) => e.textContent.includes(t) && !e.classList.contains('leave')).length, NOTICE);

(async () => {
  const b = await chromium.launch({ executablePath: browserPath(which), args: ['--use-gl=angle', '--enable-webgl', '--ignore-gpu-blocklist'] });
  const { ctx, page, errors, foreign } = await open(b);

  // the starmap, no PIN screen
  const star = await page.waitForSelector('#main canvas, canvas', { timeout: 8000 }).then(() => true).catch(() => false);
  say(star && !(await page.$('#pin:visible')), 'starmap shows, no PIN screen');
  say((await page.evaluate(async () => (navigator.serviceWorker ? (await navigator.serviceWorker.getRegistrations()).length : 0))) === 0, 'no service worker registered');

  // a folder of photos
  await page.evaluate(() => { state.view = 'grid'; go('Pictures', 'Holidays/Coast'); });
  await page.waitForSelector('#main .tile img', { timeout: 10000 }).catch(() => {});
  await sleep(2500);
  const loaded = await page.evaluate(() => [...document.querySelectorAll('#main .tile img')].filter((i) => i.complete && i.naturalWidth > 0).length);
  say(loaded >= 5, 'folder shows loaded thumbnails', `${loaded}`);
  const folderHash = await page.evaluate(() => location.hash);

  // the viewer, and the arrow key
  await page.dblclick('#main .tile:not(.icon-tile)').catch(() => {});
  await sleep(2000);
  const vImg = () => page.evaluate(() => { const i = [...document.querySelectorAll('#viewer img')].find((x) => x.offsetParent && x.naturalWidth > 0); return i ? i.currentSrc : null; });
  const first = await vImg();
  say(!!first && !(await page.$eval('#viewer', (v) => v.hidden)), 'viewer opens with the picture', first || 'no image');
  await page.keyboard.press('ArrowRight');
  await sleep(1500);
  const second = await vImg();
  say(!!second && second !== first, 'arrow key shows the next picture');
  const viewHash = await page.evaluate(() => location.hash);
  if (viewHash !== folderHash) {
    await page.reload(); await sleep(3000);
    say(!(await page.$eval('#viewer', (v) => v.hidden)), 'reload keeps the viewer open', viewHash);
  }
  await page.keyboard.press('Escape');
  await sleep(500);

  // reload on a folder address and on the timeline
  await page.reload(); await sleep(3000);  // folders live in the history entry, as in the app
  const fstate = await page.evaluate(() => [state.share, state.path, document.querySelectorAll('#main .tile img').length, document.querySelectorAll('#main .tile').length, !document.querySelector('#viewer').hidden, state.view]);
  say(fstate[2] >= 5, 'reload in a folder shows the folder', JSON.stringify(fstate));
  await page.evaluate(() => { location.hash = '#/timeline'; });
  await sleep(3000);
  await page.reload(); await sleep(3500);
  const tl = await page.evaluate(() => [...document.querySelectorAll('#main img')].filter((i) => i.complete && i.naturalWidth > 0).length);
  say(tl >= 5, 'timeline (after reload) shows pictures', `${tl}`);

  // changes are refused with the notice; the app stays usable
  const r = await page.evaluate(async () => { const x = await fetch('/api/rename', { method: 'POST', headers: { 'X-Stargate': '1' }, body: '{}' }); return x.status; });
  await sleep(500);
  say(r === 403 && (await notices(page)) === 1, 'rename is refused with one notice', `status ${r}`);
  await page.evaluate(async () => { await fetch('/api/zip', { method: 'POST', body: '{}' }); await fetch('/api/mkdir', { method: 'POST', body: '{}' }); });
  await sleep(300);
  say((await notices(page)) === 1, 'several refusals in a row still show one notice');
  await page.evaluate(() => go('Pictures', 'Garden')); await sleep(2000);
  say((await page.evaluate(() => document.querySelectorAll('#main .tile img').length)) >= 5, 'a folder still opens after a refusal');

  // uploads: no upload starts, the notice shows
  await page.evaluate(() => document.querySelectorAll('.toast').forEach((t) => t.remove()));
  await page.setInputFiles('#fileInput', { name: 'a.jpg', mimeType: 'image/jpeg', buffer: Buffer.from([0xff, 0xd8, 0xff]) });
  await sleep(1200);
  const upStarted = await page.evaluate(() => !!document.querySelector('.toast .t-title') && [...document.querySelectorAll('.toast')].some((t) => /upload|sending|%/i.test(t.textContent) && !t.textContent.includes('preview')));
  say((await notices(page)) === 1 && !upStarted, 'choosing a file to upload shows the notice, no upload starts');

  // single download of a picture works; the PIN step-up never appears
  const fid = await page.evaluate(() => { for (const k of Object.keys(DEMO.responses).filter((x) => x.startsWith('POST /api/list'))) { const e = (DEMO.responses[k].body.entries || []).find((x) => x.kind === 'image'); if (e) return e.id; } return null; });
  const dl = await page.evaluate(async (id) => (await fetch('./f/' + id)).status, fid);
  say(dl === 200, 'single picture download works');
  say(!(await page.$('#stepPin:visible, .stepup:visible')), 'no PIN step-up shown');

  // search: a suggested query looks inside photos; others match names
  const s1 = await page.evaluate(async () => (await (await fetch('/api/search', { method: 'POST', body: JSON.stringify({ q: 'sunset', limit: 200 }) })).json()));
  say(s1.smart && s1.smart.results && s1.smart.results.length > 0, 'suggested search "sunset" has smart results');
  const s2 = await page.evaluate(async () => (await (await fetch('/api/search', { method: 'POST', body: JSON.stringify({ q: 'coast', limit: 200 }) })).json()));
  say(s2.results && s2.results.length > 0 && (await page.evaluate(() => DEMO.nameSearched)) === true, 'other search "coast" finds files by name', `${s2.results && s2.results.length}`);

  // every offered search finds something; filters keep a suggested search smart
  const weak = await page.evaluate(async () => { const out = []; for (const q of DEMO.suggested) {
    const r = await (await fetch('/api/search', { method: 'POST', body: JSON.stringify({ q, limit: 200 }) })).json();
    const n = ((r.smart && r.smart.results) || []).length + (r.results || []).length; if (n < 3) out.push(q + ':' + n); } return out; });
  say(weak.length === 0, 'every suggested search finds at least 3 things', weak.join(' '));
  const fil = await page.evaluate(async () => (await (await fetch('/api/search', { method: 'POST', body: JSON.stringify({ q: 'sunset', limit: 200, kind: 'photo', sort: 'new' }) })).json()));
  say(fil.smart && fil.smart.results && fil.smart.results.length > 0, 'a filtered suggested search stays smart');
  await page.evaluate(() => openSearch('')); await sleep(1500);
  say(!(await page.evaluate((t) => document.querySelector('#main').textContent.includes(t), FALLBACK)), 'an empty search page shows no name-search line');

  // unrecorded reads answer empty, never error
  const u = await page.evaluate(async () => { const x = await fetch('/api/list', { method: 'POST', body: JSON.stringify({ share: 'Pictures', path: 'Nope' }) }); return [x.status, await x.json()]; });
  say(u[0] === 200 && Array.isArray(u[1].entries) && u[1].entries.length === 0, 'an unrecorded folder answers empty');

  // the preview banner, its links, the notice's link
  await page.evaluate(() => go('Pictures', 'Garden')); await sleep(1500);
  const bar = await page.evaluate(() => { const b = document.querySelector('.demo-bar'); if (!b) return null;
    const r = b.getBoundingClientRect(), t = document.querySelector('.topbar').getBoundingClientRect();
    return { text: b.textContent, bottom: r.bottom, topbar: t.top, links: [...b.querySelectorAll('a')].map((a) => [a.textContent.trim(), a.getAttribute('href')]) }; });
  say(!!bar && bar.text.includes(BANNER), 'banner shows its text');
  say(!!bar && bar.bottom <= bar.topbar + 0.5, 'banner sits above the app header, not over it', bar && `${bar.bottom} vs ${bar.topbar}`);
  say(!!bar && JSON.stringify(bar.links) === JSON.stringify([['About Stargate', '../'], ['Get started', '../#get-started']]), 'banner links', bar && JSON.stringify(bar.links));
  await page.evaluate(() => { document.querySelectorAll('.toast').forEach((t) => t.remove()); demoNotice(); });
  await sleep(400);
  say(await page.evaluate((t) => [...document.querySelectorAll('.toast')].some((e) => e.textContent.includes(t) && e.querySelector('.t-act') && e.querySelector('.t-act').textContent.trim() === 'Get started'), NOTICE), 'notice has a Get started button');

  // suggested searches in the search box, and the name-search line
  await page.evaluate(() => openCmdk()); await sleep(500);
  const chips = await page.evaluate(() => [...document.querySelectorAll('#cmdk .demo-chips button')].map((b) => b.textContent.trim()));
  say(JSON.stringify(chips) === JSON.stringify(await page.evaluate(() => DEMO.suggested)), 'search box offers the suggested searches', chips.join(', '));
  await page.click('#cmdk .demo-chips button:has-text("sunset")').catch(() => {});
  await sleep(2500);
  const smartShown = await page.evaluate(() => location.hash === '#/search' && document.querySelectorAll('#main img').length > 0);
  say(smartShown, 'clicking "sunset" runs that search');
  say(!(await page.evaluate((t) => document.querySelector('#main').textContent.includes(t), FALLBACK)), 'no name-search line for a suggested search');
  await page.evaluate(() => openSearch('coast')); await sleep(2500);
  say(await page.evaluate((t) => document.querySelector('#main').textContent.includes(t), FALLBACK), 'name-search line shows for other searches');

  // a phone, light theme kept after reload, banner clear of the bars
  const ph = await open(b, { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'light' });
  await sleep(3000);
  await ph.page.evaluate(() => { localSet('theme', 'light'); applyTheme('light'); go('Pictures', 'Garden'); });
  await sleep(1500);
  await ph.page.reload(); await sleep(3000);
  const phone = await ph.page.evaluate(() => { const b = document.querySelector('.demo-bar'), t = document.querySelector('.topbar').getBoundingClientRect(),
    tab = document.querySelector('.tabbar').getBoundingClientRect();
    return { theme: document.documentElement.getAttribute('data-theme'), bar: b ? b.getBoundingClientRect().bottom : 1e9, top: t.top, tabTop: tab.top, tabBottom: tab.bottom, h: innerHeight }; });
  say(phone.theme === 'light', 'phone: light theme kept after reload');
  say(phone.bar <= phone.top + 0.5 && phone.tabBottom <= phone.h + 0.5 && phone.tabTop >= phone.bar, 'phone: banner clear of the header and bottom bar', JSON.stringify(phone));
  errors.push(...ph.errors); foreign.push(...ph.foreign);
  await ph.ctx.close();

  const realErrors = errors.filter((e) => !/favicon/.test(e));
  say(realErrors.length === 0, 'no page or console errors', realErrors.slice(0, 3).join(' | '));
  say(foreign.length === 0, 'no requests leave the site', foreign.slice(0, 3).join(' '));
  await ctx.close();
  await b.close();
  console.log(failed ? `${failed} failed` : 'all passed');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
