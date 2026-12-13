const CACHE_NAME = "minigpt-shell-v3";
const CORE_URLS = [
  "/",
  "/training",
  "/integrations",
  "/static/style.css",
  "/static/app.js",
  "/static/manifest.webmanifest",
  "/static/app-icon.svg",
  "/static/icons/app-192.png",
  "/static/icons/app-512.png",
  "/static/offline.html",
];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await Promise.all(CORE_URLS.map(async (url) => {
      try {
        const response = await fetch(url, { cache: "reload" });
        if (response.ok) await cache.put(url, response);
      } catch (_) { /* the app can still install when optional pages are offline */ }
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith("minigpt-") && key !== CACHE_NAME)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  // Never cache model status, generation, media, or agent API responses.
  if (url.pathname.startsWith("/api/")) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(request, { ignoreSearch: true });
      const update = fetch(request).then((response) => {
        if (response.ok) cache.put(request, response.clone());
        return response;
      }).catch(() => null);
      return cached || await update || new Response("Offline asset unavailable", { status: 503 });
    })());
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE_NAME);
      try {
        const response = await fetch(request);
        if (response.ok) cache.put(request, response.clone());
        return response;
      } catch (_) {
        return await cache.match(request, { ignoreSearch: true })
          || await cache.match("/")
          || await cache.match("/static/offline.html")
          || new Response("You are offline. Reconnect to use the model.", { status: 503 });
      }
    })());
  }
});
