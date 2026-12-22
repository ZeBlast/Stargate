// The phone menu, and a gentle reveal of each section as it scrolls in.
(function () {
  'use strict';
  const btn = document.querySelector('.menu-btn');
  const links = document.getElementById('navlinks');
  if (btn && links) {
    btn.addEventListener('click', () => {
      const open = links.classList.toggle('open');
      btn.setAttribute('aria-expanded', String(open));
    });
    links.addEventListener('click', (e) => {
      if (e.target.closest('a')) { links.classList.remove('open'); btn.setAttribute('aria-expanded', 'false'); }
    });
  }
  const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (still || !('IntersectionObserver' in window)) return;
  document.documentElement.classList.add('js');
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); }
  }, { rootMargin: '0px 0px -8% 0px' });
  document.querySelectorAll('.band').forEach((s) => io.observe(s));
  // anything already on screen, or reached through a link, shows at once
  const showAll = () => document.querySelectorAll('.band').forEach((s) => s.classList.add('in'));
  window.addEventListener('hashchange', showAll);
  if (location.hash) showAll();
})();
