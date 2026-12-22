/* Stargate's offline page.
   This worker keeps exactly four small files: the offline page, its style,
   its script and the logo. It never stores anything from your folders, never
   stores an answer from the hub, and only steps in when the browser can't
   reach the hub at all while opening the app itself (not files, downloads,
   guest links or anything under /api/). */
const CACHE = "stargate-offline-1";  // change the number when KEEP changes
const KEEP = ["/offline.html", "/offline.css", "/offline.js", "/icon.svg"];
const DYNAMIC = ["/api/", "/f/", "/t/", "/p/", "/v/", "/link/", "/z/", "/g/", "/ca.crt"];
const WAIT_MS = 10000;

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(KEEP.map((u) => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});

function isAppPage(req) {
  if (req.mode !== "navigate" || req.method !== "GET") return false;
  const u = new URL(req.url);
  return u.origin === self.location.origin && !DYNAMIC.some((p) => u.pathname.startsWith(p));
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (isAppPage(req)) {
    e.respondWith((async () => {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), WAIT_MS);  // an asleep PC can leave the connection hanging
      try {
        return await fetch(req, { signal: ctl.signal });
      } catch (_err) {
        return (await caches.match("/offline.html")) || Response.error();
      } finally {
        clearTimeout(timer);
      }
    })());
    return;
  }
  // The offline page's own files, only while the hub can't be reached.
  const u = new URL(req.url);
  if (req.method === "GET" && u.origin === self.location.origin && KEEP.includes(u.pathname)) {
    e.respondWith(fetch(req).catch(() => caches.match(u.pathname)));
  }
});
