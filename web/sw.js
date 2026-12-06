// Vitocal Remote - Service Worker for PWA Offline Caching
const CACHE_NAME = 'vitocal-remote-v50';
const ASSETS_TO_CACHE = [
  './',
  './index.html',
  './css/styles.css?v=50',
  './js/app.js?v=50',
  './js/synoptic.js?v=50',
  './js/charts.js?v=50',
  './js/analytics.js?v=50',
  './js/commands.js?v=50',
  './js/help.js?v=50',
  './js/invite.js?v=50',
  './js/chart.min.js',
  './js/chartjs-adapter-date-fns.bundle.min.js',
  './manifest.json?v=50',
  './icons/logo-app-180.png?v=50',
  './icons/logo-app-192.png?v=50',
  './icons/logo-app-512.png',
  './icons/splash-boot.jpg?v=50'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      return cache.addAll(ASSETS_TO_CACHE);
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            return caches.delete(key);
          }
        })
      );
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);

  // Do not cache API endpoints or dynamic telemetry files
  if (url.pathname.includes('/api/') || url.pathname.endsWith('.jsonl') || url.searchParams.has('t')) {
    event.respondWith(fetch(event.request));
    return;
  }

  // Network first with cache fallback
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response && response.status === 200) {
          const responseClone = response.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(event.request, responseClone);
          });
        }
        return response;
      })
      .catch(() => caches.match(event.request))
  );
});
