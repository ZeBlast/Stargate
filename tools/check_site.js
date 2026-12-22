// node tools/check_site.js [chrome|edge] : checks the landing page and the privacy policy
// at http://127.0.0.1:8099/Stargate/ (start tools/serve.py first).
const { chromium } = require('playwright-core');
const { browserPath } = require('./browsers');

const ROOT = 'http://127.0.0.1:8099/Stargate/';
const HERO = 'Your own private file hub. Your PC serves your phone and laptops over your home Wi-Fi. No cloud, no accounts.';
const RELEASES = 'https://github.com/ZeBlast/Stargate/releases';
const which = process.argv[2] || 'chrome';
let failed = 0;
const say = (ok, what, extra = '') => { if (!ok) failed++; console.log(`${ok ? 'PASS' : 'FAIL'}  ${what}${extra ? '  (' + extra + ')' : ''}`); };

async function visit(b, url, opts = {}) {
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark', ...opts });
  const page = await ctx.newPage();
  const errors = [], foreign = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  page.on('request', (r) => { const u = new URL(r.url()); if (u.host !== '127.0.0.1:8099' && !['data:', 'blob:'].includes(u.protocol)) foreign.push(r.url()); });
  const res = await page.goto(url, { waitUntil: 'networkidle' });
  return { ctx, page, errors, foreign, status: res ? res.status() : 0 };
}

(async () => {
  const b = await chromium.launch({ executablePath: browserPath(which) });
  for (const size of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
    const tag = size.width < 500 ? 'phone' : 'desktop';
    const v = await visit(b, ROOT, { viewport: size, ...(size.width < 500 ? { isMobile: true, hasTouch: true, deviceScaleFactor: 2 } : {}) });
    const p = v.page;
    const info = await p.evaluate(([hero, rel]) => {
      const vis = (a) => { const r = a.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(a).visibility !== 'hidden'; };
      const links = [...document.querySelectorAll('a')];
      const has = (href) => links.some((a) => a.getAttribute('href') === href && vis(a));
      const imgs = [...document.querySelectorAll('img')];
      const gd = document.getElementById('google-drive');
      return {
        title: document.title, h1: !!document.querySelector('h1'), hero: document.body.innerText.includes(hero),
        demo: has('demo/'), privacy: has('privacy'), releases: has(rel),
        gd: !!gd && /read-only/i.test(gd.innerText) && /off by default/i.test(gd.innerText) && !!gd.querySelector('a[href="privacy"]'),
        sections: ['what', 'how', 'private', 'google-drive', 'get-started'].filter((id) => !document.getElementById(id)),
        badImgs: imgs.filter((i) => !i.hasAttribute('alt') || (!i.alt.trim() && !i.closest('[aria-label]')) || !(i.complete && i.naturalWidth > 0)).map((i) => i.getAttribute('src')),
        lazy: imgs.length, hscroll: document.documentElement.scrollWidth > innerWidth + 1,
        clipped: (() => { const w = document.querySelector('.hero .wordmark.big'), c = document.querySelector('.hero-text'); if (!w || !c) return true;
          const r = document.createRange(); r.selectNodeContents(w); return r.getBoundingClientRect().right > c.getBoundingClientRect().right + 1; })(),
      };
    }, [HERO, RELEASES]);
    // images may be lazy: scroll through, then check again
    await p.evaluate(async () => { for (let y = 0; y < document.body.scrollHeight; y += 600) { scrollTo(0, y); await new Promise((r) => setTimeout(r, 120)); } scrollTo(0, 0); });
    await p.waitForTimeout(800);
    info.badImgs = await p.evaluate(() => [...document.querySelectorAll('img')].filter((i) => !i.hasAttribute('alt') || (!i.alt.trim() && !i.closest('[aria-label]')) || !(i.complete && i.naturalWidth > 0)).map((i) => i.getAttribute('src')));
    say(v.status === 200 && /Stargate/.test(info.title) && info.h1, `${tag}: page loads with a title and heading`);
    say(info.hero, `${tag}: hero line`);
    say(info.demo && info.privacy && info.releases, `${tag}: links to the preview, the policy and the releases`, JSON.stringify([info.demo, info.privacy, info.releases]));
    say(info.gd, `${tag}: Google Drive section says read-only, off by default, links the policy`);
    const claims = await p.evaluate(() => document.body.innerText);
    say(!/Nothing leaves your network unless you turn on Google Drive/i.test(claims) && /drive\.file|Stargate folder only/i.test(claims), `${tag}: no over-broad network claim; all three Drive choices`);
    say(info.sections.length === 0, `${tag}: all sections present`, info.sections.join(','));
    say(info.badImgs.length === 0, `${tag}: every picture loads and has a description`, info.badImgs.join(' '));
    say(!info.hscroll, `${tag}: no sideways scrolling`);
    say(!info.clipped, `${tag}: the big wordmark fits its column`);
    // keyboard: Tab reaches the links in every section
    const reached = await p.evaluate(() => {
      const f = [...document.querySelectorAll('a[href], button')].filter((e) => !e.disabled && e.tabIndex >= 0 && e.offsetParent);
      return ['what', 'how', 'private', 'google-drive', 'get-started'].filter((id) => { const s = document.getElementById(id); return s && !f.some((e) => s.contains(e)) && s.querySelector('a, button'); });
    });
    say(reached.length === 0, `${tag}: links in every section are reachable by keyboard`, reached.join(','));
    say(v.errors.length === 0, `${tag}: no page or console errors`, v.errors.slice(0, 3).join(' | '));
    say(v.foreign.length === 0, `${tag}: no requests leave the site`, v.foreign.slice(0, 3).join(' '));
    await v.ctx.close();
  }

  // the privacy policy, at both addresses
  for (const url of [ROOT + 'privacy', ROOT + 'privacy.html']) {
    const v = await visit(b, url);
    const t = await v.page.evaluate(() => ({ h1: (document.querySelector('h1') || {}).textContent || '', text: document.body.innerText,
      back: !!document.querySelector('a[href="./"]') }));
    say(v.status === 200 && /Privacy policy/i.test(t.h1), `policy loads at ${url.replace(ROOT, '/')}`);
    const words = ['Limited Use', 'read-only', 'no cookies', 'GitHub', 'drive.file', 'Hugging Face', 'PyPI', 'virus scanner'].filter((w) => !t.text.toLowerCase().includes(w.toLowerCase()));
    say(words.length === 0, `policy covers Limited Use, read-only, no cookies, GitHub`, words.join(','));
    say(t.back, 'policy links back to the home page');
    say(v.errors.length === 0 && v.foreign.length === 0, 'policy: no errors, no outside requests', [...v.errors, ...v.foreign].slice(0, 3).join(' '));
    await v.ctx.close();
  }
  await b.close();
  console.log(failed ? `${failed} failed` : 'all passed');
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
