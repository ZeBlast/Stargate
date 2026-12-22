// The preview's own bits of interface: the banner at the top, the suggested
// searches in the search box and on the search page, and a quiet line when a
// search could only match names. Loaded after demo-shim.js, before app.js.
(function () {
  'use strict';
  const BANNER = 'Preview with example pictures. Nothing here touches your files.';
  const FALLBACK = 'In the preview, only the suggested searches look inside photos.';
  const DEMO = window.DEMO;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  // ---- the banner: fixed at the top; its height pushes the app down ----
  function banner() {
    const bar = el('div', 'demo-bar');
    bar.setAttribute('role', 'note');
    const mark = el('span', 'demo-tag', 'Preview');
    const text = el('span', 'demo-text', BANNER);
    const links = el('span', 'demo-links');
    const about = el('a', '', 'About Stargate'); about.href = '../';
    const start = el('a', 'demo-start', 'Get started'); start.href = '../#get-started';
    links.append(about, start);
    bar.append(mark, text, links);
    document.body.prepend(bar);
    const fit = () => document.documentElement.style.setProperty('--demo-bar', bar.offsetHeight + 'px');
    fit();
    new ResizeObserver(fit).observe(bar);
  }

  // ---- suggested searches ----
  function chipRow(onPick) {
    const row = el('div', 'demo-chips');
    row.setAttribute('aria-label', 'Suggested searches');
    row.append(el('span', 'demo-chips-label', 'Try'));
    for (const q of DEMO.suggested) {
      const b = el('button', 'demo-chip', q);
      b.type = 'button';
      b.addEventListener('click', () => onPick(q));
      row.append(b);
    }
    return row;
  }
  function runSearch(q) {
    if (typeof window.closeCmdk === 'function') window.closeCmdk();
    if (typeof window.openSearch === 'function') window.openSearch(q);
  }
  function cmdkChips() {
    const input = document.getElementById('cmdkInput');
    if (!input || document.querySelector('#cmdk .demo-chips')) return;
    const row = chipRow(runSearch);
    input.parentElement.after(row);
    const sync = () => { row.hidden = input.value.trim() !== ''; };
    input.addEventListener('input', sync);
    sync();
  }

  // ---- the search page: chips on top, and the name-search line when it applies ----
  let nameOnly = false;
  window.addEventListener('demo:namesearch', () => { nameOnly = true; setTimeout(paintSearch, 0); });
  window.addEventListener('demo:smartsearch', () => { nameOnly = false; setTimeout(paintSearch, 0); });
  function paintSearch() {
    const main = document.getElementById('main');
    if (!main) return;
    let top = main.querySelector(':scope > .demo-search');
    if (!location.hash.startsWith('#/search')) { if (top) top.remove(); return; }
    if (!top) {
      top = el('div', 'demo-search');
      top.append(chipRow(runSearch));
      main.prepend(top);
    }
    let line = top.querySelector('.demo-fallback');
    if (nameOnly && !line) { line = el('p', 'demo-fallback', FALLBACK); top.append(line); }
    if (!nameOnly && line) line.remove();
  }

  function start() {
    banner();
    cmdkChips();
    const main = document.getElementById('main');
    // the app redraws #main on every search; put the chips and the line back each time
    if (main) new MutationObserver(() => {
      if (location.hash.startsWith('#/search') && !main.querySelector(':scope > .demo-search')) paintSearch();
    }).observe(main, { childList: true });
    window.addEventListener('hashchange', paintSearch);
    window.addEventListener('popstate', paintSearch);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
