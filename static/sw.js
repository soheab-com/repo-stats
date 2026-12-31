/* Lets the installed app open without a connection. Always tries the server first, and never keeps anyone's numbers. */
const CACHE = 'repo-stats', home = new URL('./', self.registration.scope).href;

self.addEventListener('install', event => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then(cache => cache.add(new Request(home, { headers: { 'X-Offline-Copy': '1' } }))));
});
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const url = event.request.url.split(/[?#]/)[0];
  if (event.request.method !== 'GET' || (url !== home && !url.startsWith(home + 'static/'))) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const response = await fetch(event.request);
      if (response.ok && !response.redirected) event.waitUntil(cache.put(url, response.clone()));
      return response;
    } catch (error) {
      return await cache.match(url) || Promise.reject(error);
    }
  })());
});
