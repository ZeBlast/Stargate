// The front page's picture comes to life: the app's own starmap (the same file the
// preview uses), without its panels. The still picture stays where motion is
// unwanted, data is being saved, or the browser has no WebGL 2.
(function () {
  'use strict';
  const sky = document.getElementById('heroSky'), box = document.getElementById('heroMap');
  if (!sky || !box) return;
  const c = navigator.connection;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches || (c && c.saveData)) return;
  if (!document.createElement('canvas').getContext('webgl2')) return;
  const add = (src) => new Promise((ok, bad) => { const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = bad; document.head.appendChild(s); });
  const model = {
    hub: { name: 'Home PC', folders: 3 }, disk: { pct: 64, usedText: '', freeText: '' }, xfer: 2, blocked: 0, arrivals: 0, log: [], incoming: [],
    planets: [{ id: 'a', name: 'Laptop', on: true }, { id: 'b', name: 'Desktop', on: true }],
    shuttles: [{ id: 'p', name: 'Phone', on: true }], pods: [], stars: [],
    worms: [{ id: 'w', name: 'Phone backup', from: 'p', to: 'gate', status: 'running' }],
  };
  async function start() {
    try {
      await add('demo/vendor/three/three.bundle.min.js');
      await add('demo/starmap.js');
      const phone = innerWidth <= 720;
      const map = window.Starmap.mount(box, {
        bare: true, saver: phone, distance: phone ? 1.75 : 1.12,
        offset: (w) => (w <= 720 ? [0, .24] : [.2, .04]),   // where the station sits, beside or under the words
      });
      if (!map.gl) return;
      map.update(model);
      setTimeout(() => { sky.classList.add('live'); document.documentElement.classList.add('hero-live'); }, 900);
      setInterval(() => { if (!document.hidden) { model.arrivals++; map.update(model); } }, 14000);  // now and then a file arrives
    } catch (e) { /* the still picture is fine */ }
  }
  // Drawing stops while it is scrolled out of sight (starmap.js skips a detached map)
  const go = () => {
    start();
    new IntersectionObserver((es) => { const on = es[es.length - 1].isIntersecting; if (on && !box.isConnected) sky.appendChild(box); else if (!on && box.isConnected) box.remove(); }).observe(sky);
  };
  const idle = () => (window.requestIdleCallback ? requestIdleCallback(go, { timeout: 1500 }) : setTimeout(go, 300));
  if (document.readyState === 'complete') idle(); else addEventListener('load', idle);
})();
