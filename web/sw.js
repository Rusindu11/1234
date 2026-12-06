// CryptoAI PRO web — service worker.
// Strategy: network-first for HTML/navigation (fresh market logic on every visit),
// stale-while-revalidate for same-origin static assets. Exchange/AI APIs always
// go to the network (never cached).
const VERSION = 'cryptoai-shell-v2';
const SHELL = [
  '/',
  '/manifest.webmanifest',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
  '/icons/icon-maskable-512.png',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(VERSION).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);

  // Never intercept exchange/AI API calls — always live network.
  const apiHosts = ['api.binance.com', 'api.bybit.com', 'www.okx.com', 'openrouter.ai', 'router.huggingface.co', 'api.openai.com', 'ws.binance.com'];
  if (apiHosts.some((h) => url.hostname === h || url.hostname.endsWith('.' + h))) return;

  // Navigation / HTML: network-first, fall back to cached shell offline.
  if (request.mode === 'navigate' || url.pathname === '/' || url.pathname.endsWith('.html')) {
    event.respondWith(
      fetch(request)
        .then((res) => {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put('/', copy));
          return res;
        })
        .catch(() => caches.match('/'))
    );
    return;
  }

  // Same-origin static assets: stale-while-revalidate.
  if (url.origin === self.location.origin) {
    event.respondWith(
      caches.match(request).then((cached) => {
        const network = fetch(request).then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(VERSION).then((c) => c.put(request, copy));
          }
          return res;
        });
        return cached || network;
      })
    );
  }
});
