// The preview's stand-in for a hub. Loaded before app.js: it answers the app's
// requests from answers recorded on a demo hub (data/responses.json), refuses
// anything that would change something with one friendly notice, and keeps the
// app from installing a service worker or opening a live connection.
(function () {
  'use strict';
  const NOTICE = 'This is a preview. Run your own hub to do this.';
  const START = '../#get-started';

  function loadJSON(url) {
    const x = new XMLHttpRequest();
    x.open('GET', url, false);  // once, before the app starts
    x.send();
    return x.status === 200 ? JSON.parse(x.responseText) : null;
  }
  const responses = loadJSON('data/responses.json') || {};
  const suggested = loadJSON('data/suggested.json') || [];

  // Requests that only read, or that the app sends in the background (watching a
  // folder, keeping a viewer alive, acknowledging a notice). These never show the notice.
  const READ_POST = new Set(['/api/thumbs', '/api/search', '/api/list', '/api/timeline', '/api/dirsize', '/api/check',
    '/api/meta', '/api/albums/get', '/api/thumbs/progress', '/api/activity', '/api/presence', '/api/collections',
    '/api/favs', '/api/opening']);
  const QUIET_POST = new Set(['/api/live/watch', '/api/view/alive', '/api/view/done', '/api/thumbs/poster',
    '/api/scrub/dismiss', '/api/stepup', '/api/login', '/api/logout', '/api/check/hash']);
  const quiet = (p) => QUIET_POST.has(p) || /\/ack$/.test(p);
  const IDENT = ['share', 'path', 'q', 'dev', 'id', 'within', 'kind', 'name'];

  // index of recorded answers by "METHOD path", for close matches
  const byPath = {};
  for (const k of Object.keys(responses)) {
    const head = k.split('#')[0].split('?')[0];
    (byPath[head] = byPath[head] || []).push(k);
  }
  const bodyOf = (k) => { const i = k.indexOf('#'); if (i < 0) return {}; try { return JSON.parse(k.slice(i + 1)); } catch { return {}; } };

  function lookup(method, path, url, body) {
    const exact = responses[demoKey(method, url, body)];
    if (exact) return exact;
    let want = {};
    try { want = body ? JSON.parse(body) : Object.fromEntries(new URL(url, location.href).searchParams); } catch { want = {}; }
    let best = null, bestScore = -1;
    for (const k of byPath[method + ' ' + path] || []) {
      const have = Object.assign({}, bodyOf(k), Object.fromEntries(new URL(k.split('#')[0].split(' ')[1], 'http://x').searchParams));
      if (IDENT.some((f) => (want[f] ?? null) !== (have[f] ?? null) && (f in want || f in have))) continue;
      const score = Object.keys(want).filter((f) => JSON.stringify(want[f]) === JSON.stringify(have[f])).length;
      if (score > bestScore) { best = responses[k]; bestScore = score; }
    }
    return best;
  }

  // the shape of an empty answer: the same keys as a recorded one, lists emptied
  function emptyLike(method, path, want) {
    const k = (byPath[method + ' ' + path] || [])[0];
    if (!k) return {};
    const src = responses[k].body;
    if (Array.isArray(src)) return [];
    if (!src || typeof src !== 'object') return {};
    const out = {};
    for (const [f, v] of Object.entries(src)) out[f] = Array.isArray(v) ? [] : (typeof v === 'number' ? 0 : (v && typeof v === 'object' ? {} : v));
    for (const f of IDENT) if (want && f in want) out[f] = want[f];
    return out;
  }

  // ---- search: suggested queries were recorded; anything else matches names ----
  const DEMO = window.DEMO = { responses, suggested, nameSearched: false };
  const allItems = (() => {
    const items = [], seen = new Set();
    const shares = (responses['GET /api/shares'] || {}).body || {};
    const devName = (share) => {
      const m = /^@link:([^:]+):/.exec(share);
      if (!m) return ['hub', shares.name || 'Home PC'];
      const l = (shares.links || []).find((x) => x.id === m[1]);
      return [m[1], l ? l.name : 'Computer'];
    };
    for (const k of byPath['POST /api/list'] || []) {
      const b = responses[k].body || {};
      const [dev, device] = devName(b.share || '');
      for (const e of b.entries || []) {
        if (seen.has((e.id || e.name) + b.share + b.path)) continue;
        seen.add((e.id || e.name) + b.share + b.path);
        items.push(Object.assign({}, e, { share: b.share, parent: b.path || '', dev, device, online: true,
          kind: e.kind === 'image' ? 'photo' : e.kind }));
      }
    }
    return items;
  })();
  DEMO.nameSearch = function (q) {
    const words = String(q || '').toLowerCase().split(/\s+/).filter(Boolean);
    const hits = allItems.filter((e) => words.every((w) => (e.parent + '/' + e.name).toLowerCase().includes(w)));
    DEMO.nameSearched = true;
    window.dispatchEvent(new CustomEvent('demo:namesearch', { detail: { q, n: hits.length } }));
    const kinds = {};
    for (const h of hits) kinds[h.kind] = (kinds[h.kind] || 0) + 1;
    return { results: hits, total: hits.length, truncated: false, chips: [], terms: words, sort: null,
      facets: { kind: kinds, dev: [] } };
  };
  DEMO.nameSearch.empty = () => ({ results: [], total: 0, truncated: false, chips: [], terms: [], sort: null, facets: { kind: {}, dev: [] } });
  function search(body) {
    let want = {};
    try { want = JSON.parse(body || '{}'); } catch { want = {}; }
    if (want.smart_only) return {};
    const q = String(want.q || '').trim().toLowerCase();
    if (!q) { DEMO.nameSearched = false; window.dispatchEvent(new CustomEvent('demo:smartsearch', { detail: { q } })); return DEMO.nameSearch.empty(); }
    if (suggested.includes(q)) {
      const hit = lookup('POST', '/api/search', '/api/search', JSON.stringify({ q: q, limit: 200, smart_limit: 50, sort: null, view: null }));
      if (hit) { DEMO.nameSearched = false; window.dispatchEvent(new CustomEvent('demo:smartsearch', { detail: { q } })); return hit.body; }
    }
    return DEMO.nameSearch(q);
  }

  // ---- the notice ----
  let lastNotice = 0;
  window.demoNotice = function () {
    const now = Date.now();
    const open = [...document.querySelectorAll('.toast')].some((t) => t.textContent.includes(NOTICE) && !t.classList.contains('leave'));
    if (open || now - lastNotice < 1500) return;
    lastNotice = now;
    if (typeof window.toast === 'function') {
      window.toast(NOTICE, { type: 'info', ms: 6000, action: { label: 'Get started', fn: () => { location.href = START; } } });
    } else {
      setTimeout(window.demoNotice, 300);
      lastNotice = 0;
    }
  };

  // ---- answers ----
  const json = (status, data) => new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
  function refuse() { window.demoNotice(); return { status: 403, data: { error: '' } }; }  // the app shows nothing for an empty error

  let clipPolls = 0;
  function answer(method, url, body) {
    const u = new URL(url, location.href);
    const path = u.pathname;
    let want = {};
    try { want = body ? JSON.parse(body) : {}; } catch { want = {}; }
    if (method === 'GET' || method === 'HEAD') {
      if (path === '/api/clip') return { status: 200, data: (responses[demoKey('GET', '/api/clip?after=0&wait=0')] || {}).body || { items: [] }, delay: clipPolls++ ? 25000 : 0 };
      const hit = lookup('GET', path, path + u.search, null);
      return { status: 200, data: hit ? hit.body : emptyLike('GET', path, Object.fromEntries(u.searchParams)) };
    }
    if (path === '/api/thumbs') return { status: 200, data: null, thumbs: (want.ids || []) };
    if (path === '/api/search') return { status: 200, data: search(body) };
    if (READ_POST.has(path)) {
      const hit = lookup('POST', path, path, body);
      return { status: 200, data: hit ? hit.body : emptyLike('POST', path, want) };
    }
    if (quiet(path)) return { status: 200, data: {} };
    return refuse();
  }

  // /api/thumbs answers in the app's packed format with every picture listed as
  // "other", so the app loads each one from its own address (t/<id>).
  function thumbsPack(ids) {
    const head = new TextEncoder().encode(JSON.stringify({ items: [], nopic: [], other: ids }));
    const buf = new Uint8Array(4 + head.length);
    new DataView(buf.buffer).setUint32(0, head.length);
    buf.set(head, 4);
    return buf;
  }

  const isOurs = (url) => {
    const u = new URL(url, location.href);
    return u.origin === location.origin && (u.pathname.startsWith('/api/') || u.pathname === '/ca.crt');
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const realFetch = window.fetch.bind(window);
  window.fetch = async function (input, init = {}) {
    const url = typeof input === 'string' ? input : (input instanceof URL ? input.href : input.url);
    if (!isOurs(url)) return realFetch(input, init);
    const method = String(init.method || (input instanceof Request ? input.method : 'GET')).toUpperCase();
    if (new URL(url, location.href).pathname === '/ca.crt') return new Response('', { status: 404 });
    let body = init.body;
    if (body instanceof FormData || body instanceof Blob || body instanceof ArrayBuffer || ArrayBuffer.isView(body)) body = '{}';
    const a = answer(method, url, body == null ? null : String(body));
    if (a.delay) await sleep(a.delay);
    await sleep(40);  // a hub is never instant; the app's loading states expect a moment
    if (a.thumbs) return new Response(thumbsPack(a.thumbs), { status: 200, headers: { 'Content-Type': 'application/octet-stream' } });
    return json(a.status, a.data);
  };

  // uploads use XMLHttpRequest; give them the same answers, asynchronously
  const RealXHR = window.XMLHttpRequest;
  window.XMLHttpRequest = function () {
    const x = new RealXHR();
    let ours = false, method = 'GET', url = '';
    const open = x.open;
    x.open = function (m, u, ...rest) { method = String(m).toUpperCase(); url = u; ours = isOurs(u); if (!ours) return open.call(x, m, u, ...rest); };
    const send = x.send;
    x.send = function (body) {
      if (!ours) return send.call(x, body);
      const a = answer(method, url, typeof body === 'string' ? body : '{}');
      const text = JSON.stringify(a.data);
      Object.defineProperties(x, { readyState: { value: 4 }, status: { value: a.status }, responseText: { value: text },
        response: { value: text }, statusText: { value: a.status === 200 ? 'OK' : 'Forbidden' } });
      setTimeout(() => { x.dispatchEvent(new Event('readystatechange')); x.dispatchEvent(new ProgressEvent('load')); x.dispatchEvent(new ProgressEvent('loadend')); }, 60);
    };
    for (const k of ['setRequestHeader', 'abort']) { const f = x[k]; x[k] = function (...a) { if (!ours) return f.apply(x, a); }; }
    return x;
  };

  // beacons, the live connection, the service worker
  if (navigator.sendBeacon) {
    const realBeacon = navigator.sendBeacon.bind(navigator);
    navigator.sendBeacon = (url, data) => (isOurs(url) ? true : realBeacon(url, data));
  }
  const RealES = window.EventSource;
  window.EventSource = function (url, opts) {
    if (!isOurs(url)) return new RealES(url, opts);
    const t = new EventTarget();
    t.readyState = 1; t.url = url; t.close = () => { t.readyState = 2; };
    t.onopen = t.onmessage = t.onerror = null;
    setTimeout(() => { const e = new Event('open'); t.dispatchEvent(e); if (t.onopen) t.onopen(e); }, 50);
    return t;
  };
  if (navigator.serviceWorker) {
    try { navigator.serviceWorker.register = () => Promise.resolve({ unregister: () => Promise.resolve(true) }); } catch { /* read-only */ }
  }

  // files chosen, dropped or pasted: the notice, before the app starts an upload
  const hasFiles = (dt) => dt && [...(dt.types || [])].includes('Files');
  document.addEventListener('change', (e) => {
    const el = e.target;
    if (el && el.type === 'file' && el.files && el.files.length) {
      e.stopImmediatePropagation(); el.value = ''; window.demoNotice();
    }
  }, true);
  document.addEventListener('drop', (e) => { if (hasFiles(e.dataTransfer)) { e.preventDefault(); e.stopImmediatePropagation(); window.demoNotice(); } }, true);
  document.addEventListener('paste', (e) => {
    if (e.clipboardData && [...e.clipboardData.items].some((i) => i.kind === 'file')) { e.preventDefault(); e.stopImmediatePropagation(); window.demoNotice(); }
  }, true);
})();
