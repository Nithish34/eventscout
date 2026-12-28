/* EventScout Service Worker v4 — Network-first data & HTML + cache-first hashed Vite assets */

const SHELL_CACHE = "eventscout-shell-v4";
const DATA_CACHE = "eventscout-data-v4";

const SHELL_ASSETS = [
  "/",
  "/manifest.json",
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
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname === "/sw.js") return;

  // Network-first (ETag revalidation) for JSON event snapshots; offline fallback to DATA_CACHE
  if (url.pathname.startsWith("/static/data/")) {
    event.respondWith(networkFirst(req, DATA_CACHE));
    return;
  }

  // Network-first for HTML navigations so deploys & refreshes always pick up the newest React bundle
  if (req.mode === "navigate" || url.pathname === "/" || url.pathname === "/index.html") {
    event.respondWith(networkFirst(req, SHELL_CACHE, "/"));
    return;
  }

  // Cache-first for Vite content-hashed immutable bundles (/assets/*)
  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(
      caches.match(req).then(
        (cached) =>
          cached ||
          fetch(req).then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(SHELL_CACHE).then((c) => c.put(req, copy));
            }
            return res;
          })
      )
    );
    return;
  }

  // Stale-while-revalidate for remaining static assets (e.g. manifest.json)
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
