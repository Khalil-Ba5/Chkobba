/* The service worker (served at /sw.js by ui/pwa.py; REPORT.md "PWA").
 *
 * - Versioned static files (/static/...?v=<hash>, /i18n/<lang>.js?v=<hash>,
 *   fonts with a hash in their name):
 *   cache-first. Their URL changes with their content, so a cached copy is
 *   never stale.
 * - Pages: network-first, never stored. With no network: one retry after a
 *   moment, then the offline page (precached), which retries by itself.
 * - Everything else (API, /socket.io, /admin, /auth, photos, POSTs, other
 *   sites, audio range requests): not touched at all, straight to the network.
 *
 * A new deploy gives this file a new VERSION: the browser installs it next
 * to the old one and it waits. js/pwa.js offers "Update" between games
 * (message SKIP_WAITING); otherwise it takes over on the next cold start.
 */
'use strict';
var VERSION = {{ version|tojson }};
var STATIC_CACHE = 'chk-static-' + VERSION;
var PAGES_CACHE = 'chk-offline-' + VERSION;
var OFFLINE_URL = {{ offline_url|tojson }};
var PRECACHE = {{ precache|tojson }};
var BYPASS = /^\/(?:socket\.io|api|admin|auth|dev|health|avatar\/p|sentry-test|sw\.js|manifest\.webmanifest)(?:[\/?.]|$)/;
var HASHED_FONT = /^\/static\/fonts\/[\w-]+-[0-9a-f]{6}\.woff2$/;   // the name changes with the file
var PAGE_RETRY_MS = 1500;

/* What to do with a request: 'static' (cache-first), 'page' (network-first,
 * offline page as fallback) or 'bypass' (the network, untouched). */
function route(url, method, mode, hasRange, origin) {
  origin = origin || self.location.origin;
  var u = new URL(url, origin);
  if (method !== 'GET' || u.origin !== origin) return 'bypass';
  if (BYPASS.test(u.pathname)) return 'bypass';
  if (mode === 'navigate') return 'page';
  if (hasRange) return 'bypass';
  if (u.searchParams.get('v') && (u.pathname.indexOf('/static/') === 0 || /^\/i18n\/[\w-]+\.js$/.test(u.pathname))) {
    return 'static';
  }
  if (HASHED_FONT.test(u.pathname) && !u.search) return 'static';
  return 'bypass';
}

function isOurs(name) { return name.indexOf('chk-') === 0; }

function cacheFirst(request) {
  return caches.open(STATIC_CACHE).then(function (cache) {
    return cache.match(request).then(function (hit) {
      if (hit) return hit;
      return fetch(request).then(function (resp) {
        if (resp && resp.status === 200 && resp.type === 'basic' &&
            /immutable/.test(resp.headers.get('Cache-Control') || '')) cache.put(request, resp.clone());   // only the current version
        return resp;
      });
    });
  });
}

function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

/* The page request itself goes out as navigation preload: the browser sends
 * it with the page's own headers. A fetch() from here would carry the
 * worker's User-Agent, and Android in-app browsers (Facebook, Instagram…)
 * only add their name to the page's, which the server reads (in-app notes). */
function networkFirstPage(event) {
  var request = event.request;
  var first = Promise.resolve(event.preloadResponse).then(function (pre) { return pre || fetch(request); });
  return first.catch(function () {
    return wait(PAGE_RETRY_MS).then(function () { return fetch(request); });   // a short blip: no offline page
  }).catch(function () {
    return caches.open(PAGES_CACHE).then(function (c) { return c.match(OFFLINE_URL); }).then(function (hit) {
      return hit || new Response('Offline', { status: 503, headers: { 'Content-Type': 'text/plain' } });
    });
  });
}

self.addEventListener('install', function (event) {
  event.waitUntil(Promise.all([
    caches.open(PAGES_CACHE).then(function (c) { return c.add(new Request(OFFLINE_URL, { cache: 'reload' })); }),
    caches.open(STATIC_CACHE).then(function (c) { return c.addAll(PRECACHE); }),
  ]));
  // No skipWaiting here: an update waits for js/pwa.js (between games) or a cold start.
});

self.addEventListener('activate', function (event) {
  event.waitUntil(caches.keys().then(function (names) {
    return Promise.all(names.filter(function (n) {
      return isOurs(n) && n !== STATIC_CACHE && n !== PAGES_CACHE;
    }).map(function (n) { return caches.delete(n); }));
  }).then(function () {
    return self.registration.navigationPreload ? self.registration.navigationPreload.enable() : null;
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener('message', function (event) {
  if (event.data && event.data.type === 'SKIP_WAITING') self.skipWaiting();
  if (event.data && event.data.type === 'VERSION' && event.ports[0]) event.ports[0].postMessage(VERSION);
});

self.addEventListener('fetch', function (event) {
  var req = event.request;
  var how = route(req.url, req.method, req.mode, req.headers.has('range'));
  if (how === 'static') event.respondWith(cacheFirst(req));
  else if (how === 'page') event.respondWith(networkFirstPage(event));
  // 'bypass': no respondWith, the browser goes to the network as if there were no worker.
});

self.ChkSW = { route: route, VERSION: VERSION, STATIC_CACHE: STATIC_CACHE, PAGES_CACHE: PAGES_CACHE,
               OFFLINE_URL: OFFLINE_URL, isOurs: isOurs };
