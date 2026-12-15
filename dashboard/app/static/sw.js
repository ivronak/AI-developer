/* Service worker — makes the dashboard installable and fast.
   Privacy rule: pages (HTML) and data are NEVER stored; only the public look of the app (CSS / JS / icons / fonts) is.
   Offline, a navigation shows the small /offline page. Bump VERSION to force every device to refresh its cache. */
var VERSION = "v1";
var STATIC = "apd-static-" + VERSION;
var FONTS = "apd-fonts-" + VERSION;
var SHELL = ["/offline", "/static/css/tokens.css", "/static/css/base.css", "/static/icons/icon-192.png"];

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(STATIC).then(function (c) { return c.addAll(SHELL); }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k.indexOf("apd-") === 0 && k !== STATIC && k !== FONTS; })
        .map(function (k) { return caches.delete(k); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function staleWhileRevalidate(req, cacheName) {
  return caches.open(cacheName).then(function (cache) {
    return cache.match(req).then(function (hit) {
      var net = fetch(req).then(function (res) {
        if (res && (res.ok || res.type === "opaque")) cache.put(req, res.clone());
        return res;
      }).catch(function () { return hit; });
      return hit || net;
    });
  });
}

self.addEventListener("fetch", function (e) {
  var req = e.request;
  if (req.method !== "GET") return;                         // forms, chat sends, deploys: always straight to the server
  var url = new URL(req.url);

  if (url.origin === "https://fonts.googleapis.com" || url.origin === "https://fonts.gstatic.com") {
    e.respondWith(staleWhileRevalidate(req, FONTS));
    return;
  }
  if (url.origin !== self.location.origin) return;

  if (req.mode === "navigate") {                            // a page: network only; offline → the offline page
    e.respondWith(fetch(req).catch(function () { return caches.match("/offline"); }));
    return;
  }
  if (url.pathname.indexOf("/static/") === 0) {             // the app's look: instant from cache, refreshed in the background
    e.respondWith(staleWhileRevalidate(req, STATIC));
  }
  /* everything else (live data, streams, downloads, client approval pages) is left to the network */
});
