const CACHE_NAME = 'goalscope-shell-v8';
const SHELL = ['./', './index.html', './manifest.webmanifest', './assets/styles.css', './assets/attacking-pressure.js', './assets/app.js', './assets/icon-180.png'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(CACHE_NAME)
    .then(cache => cache.addAll(SHELL))
    .then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || new URL(request.url).origin !== self.location.origin) return;

  const navigating = request.mode === 'navigate';
  const cacheKey = navigating ? './index.html' : request;
  // Register the cache update synchronously with the fetch event. Clone the
  // response before it can be consumed by the page.
  const networkResponse = fetch(request, { cache: 'no-cache' });
  const cacheUpdate = networkResponse.then(response => {
    if (!response.ok) return;
    const copy = response.clone();
    return caches.open(CACHE_NAME).then(cache => cache.put(cacheKey, copy));
  });
  event.waitUntil(cacheUpdate.catch(() => {}));
  event.respondWith(networkResponse.catch(() =>
    caches.match(cacheKey, { ignoreSearch: true }).then(cached => {
      if (cached) return cached;
      if (navigating) return caches.match('./index.html').then(fallback => fallback || Response.error());
      return Response.error();
    })
  ));
});
