/* Stargate's offline page, and the share sheet.
   This worker keeps exactly four small files: the offline page, its style,
   its script and the logo. It never stores anything from your folders, never
   stores an answer from the hub, and only steps in when the browser can't
   reach the hub at all while opening the app itself (not files, downloads,
   guest links or anything under /api/).
   Sharing to Stargate from another app (manifest "share_target") arrives
   here as a POST to /share-in. The files are held in this worker's memory
   only, never written to disk or a cache, until the app page (#/share) takes
   them once, a minute at most. */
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

let shared = null;  // { files, title, text, url, t }: the last share, in memory only
const SHARE_KEEP_MS = 60000;

self.addEventListener("message", (e) => {
  if (!e.data || e.data.type !== "share-take" || !e.ports[0]) return;
  const s = shared && Date.now() - shared.t < SHARE_KEEP_MS ? shared : null;
  shared = null;  // taken once
  e.ports[0].postMessage(s ? { files: s.files, title: s.title, text: s.text, url: s.url } : null);
});

// A "work finished" notification (app.js notifyWork) brings the app back.
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: "window" }).then((list) => {
    const c = list.find((w) => new URL(w.url).origin === self.location.origin);
    return c ? c.focus() : self.clients.openWindow("/");
  }));
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method === "POST" && new URL(req.url).pathname === "/share-in") {
    e.respondWith((async () => {
      try {
        const form = await req.formData();
        shared = { files: form.getAll("files").filter((f) => f && typeof f === "object" && f.size >= 0),
                   title: String(form.get("title") || ""), text: String(form.get("text") || ""),
                   url: String(form.get("url") || ""), t: Date.now() };
      } catch (_err) {
        shared = null;
      }
      return Response.redirect("/#/share", 303);
    })());
    return;
  }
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
