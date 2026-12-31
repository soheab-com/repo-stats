/* Lets the installed app open without a connection. Always tries the server first, and never keeps anyone's numbers. */
const CACHE = 'repo-stats', home = new URL('./', self.registration.scope).href;

/* A new version of the page has new addresses for its scripts, so the old ones can go. */
async function keepPage(cache, response) {
  const current = (await response.clone().text()).match(/assets\/\w+\//)?.[0];
  await cache.put(home, response);
  for (const { url } of await cache.keys()) {
    const old = url.startsWith(home + 'assets/') && !url.startsWith(home + current);
    if (old || (url.startsWith(home + 'static/') && /\.(js|css)$/.test(url))) await cache.delete(url);
  }
}

self.addEventListener('install', event => {
  self.skipWaiting();
  event.waitUntil(caches.open(CACHE).then(cache => cache.add(new Request(home, { headers: { 'X-Offline-Copy': '1' } }))));
});
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const url = event.request.url.split(/[?#]/)[0];
  if (event.request.method !== 'GET' || (url !== home && !url.startsWith(home + 'static/') && !url.startsWith(home + 'assets/'))) return;
  event.respondWith((async () => {
    const cache = await caches.open(CACHE);
    try {
      const response = await fetch(event.request);
      if (response.ok && !response.redirected) {
        const copy = response.clone();
        event.waitUntil(url === home ? keepPage(cache, copy) : cache.put(url, copy));
      }
      return response;
    } catch (error) {
      return await cache.match(url) || Promise.reject(error);
    }
  })());
});
