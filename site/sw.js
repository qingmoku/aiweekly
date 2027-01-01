/* AI 圈每周十件大事 · Service Worker：shell 预缓存 + 数据 stale-while-revalidate */
var VERSION = 'aiweekly-2026-W53';
var SHELL = [
  './',
  './index.html',
  './app.js',
  './style.css',
  './manifest.webmanifest',
  './icons/icon-192.png',
  './icons/icon-512.png'
];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(VERSION).then(function (c) { return c.addAll(SHELL); }).then(function () {
      return self.skipWaiting();
    })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k !== VERSION; })
        .map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== location.origin) return;
  /* 导航（含带 query 的入口）：一律回退到缓存的 index.html，离线可用 */
  if (req.mode === 'navigate') {
    e.respondWith(
      caches.open(VERSION).then(function (c) {
        return c.match('./').then(function (cached) { return cached || fetch(req); });
      })
    );
    return;
  }
  if (url.pathname.indexOf('/data/') !== -1 || url.pathname.slice(-5) === '.json') {
    /* 数据：先给缓存（离线可用），后台取新（stale-while-revalidate） */
    e.respondWith(
      caches.open(VERSION).then(function (cache) {
        return cache.match(req).then(function (cached) {
          var net = fetch(req).then(function (res) {
            if (res && res.ok) cache.put(req, res.clone());
            return res;
          }).catch(function () { return null; });
          if (cached) {
            e.waitUntil(net);
            return cached;
          }
          return net.then(function (res) { return res || Response.error(); });
        });
      })
    );
    return;
  }
  /* shell：缓存优先，离线可用 */
  e.respondWith(
    caches.match(req).then(function (cached) { return cached || fetch(req); })
  );
});
