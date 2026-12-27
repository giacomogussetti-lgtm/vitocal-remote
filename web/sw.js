// Vitocal Remote - Service Worker for PWA Offline Caching
const CACHE_NAME = 'vitocal-remote-v72';
const ASSETS_TO_CACHE = [
  './',
  './index.html',
  './css/styles.css?v=72',
  './js/app.js?v=72',
  './js/synoptic.js?v=72',
  './js/charts.js?v=72',
  './js/analytics.js?v=72',
  './js/commands.js?v=72',
  './js/help.js?v=72',
  './js/invite.js?v=72',
  './js/chart.min.js',
  './js/chartjs-adapter-date-fns.bundle.min.js',
  './manifest.json?v=72',
  './icons/logo-app-180.png?v=72',
  './icons/logo-app-192.png?v=72',
  './icons/logo-app-512.png',
  './icons/mood/mood-01-saint.webp?v=72',
  './icons/mood/mood-02-ecstatic.webp?v=72',
  './icons/mood/mood-03-proud.webp?v=72',
  './icons/mood/mood-04-happy.webp?v=72',
  './icons/mood/mood-05-sideeye.webp?v=72',
  './icons/mood/mood-06-skeptic.webp?v=72',
  './icons/mood/mood-07-annoyed.webp?v=72',
  './icons/mood/mood-08-angry.webp?v=72',
  './icons/mood/mood-09-furious.webp?v=72',
  './icons/mood/mood-10-inferno.webp?v=72'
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

  // Do not intercept cross-origin requests (GitHub API/raw), API endpoints, or dynamic telemetry files
  if (url.origin !== self.location.origin || url.pathname.includes('/api/') || url.pathname.endsWith('.jsonl') || url.searchParams.has('t')) {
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
