/* EventScout Service Worker — Always-fresh network-first caching with offline fallback */

const SHELL_CACHE = "eventscout-shell-v3";
const DATA_CACHE = "eventscout-data-v3";

const SHELL_ASSETS = [
  "/",
  "/manifest.json",
  "/static/styles.css",
  "/static/app.js",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) =>
        Promise.all(
          SHELL_ASSETS.map((asset) =>
            fetch(new Request(asset, { cache: "no-cache" }))
              .then((res) => {
                if (res.ok) return cache.put(asset, res);
              })
              .catch(() => {})
          )
        )
      )
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k !== SHELL_CACHE && k !== DATA_CACHE)
            .map((k) => caches.delete(k))
        )
      )
      .then(() => self.clients.claim())
  );
});

function networkFirst(req, cacheName, fallbackKey) {
  const fetchMode = req.cache === "reload" ? "reload" : "no-cache";
  return fetch(req.url, { cache: fetchMode })
    .then((res) => {
      if (res.ok) {
        const copy = res.clone();
        const storeKey = fallbackKey || req.url;
        caches.open(cacheName).then((c) => c.put(storeKey, copy));
      }
      return res;
    })
    .catch(() =>
      caches
        .match(fallbackKey || req.url, { ignoreSearch: Boolean(fallbackKey) })
        .then((hit) => hit || caches.match(req, { ignoreSearch: true }))
    );
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  // Only cache same-origin app shell & static snapshot files
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/sw.js") return;

  // Network-first (revalidated via ETag) for JSON event snapshots; offline fallback to DATA_CACHE
  if (url.pathname.startsWith("/static/data/")) {
    event.respondWith(networkFirst(req, DATA_CACHE));
    return;
  }

  // Network-first for HTML navigations so deep links & refreshes always pick up latest app
  if (req.mode === "navigate" || url.pathname === "/" || url.pathname === "/index.html") {
    event.respondWith(networkFirst(req, SHELL_CACHE, "/"));
    return;
  }

  // Network-first for core app bundle so deploys never leave users stuck on stale JS/CSS
  if (url.pathname === "/static/app.js" || url.pathname === "/static/styles.css") {
    event.respondWith(networkFirst(req, SHELL_CACHE, url.pathname));
    return;
  }

  // Stale-while-revalidate for remaining static assets (e.g. manifest)
  event.respondWith(
    caches.match(req).then((cached) => {
      const net = fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(SHELL_CACHE).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => cached);
      return cached || net;
    })
  );
});
