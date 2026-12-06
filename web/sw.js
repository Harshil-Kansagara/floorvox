// FloorVox service worker: makes the app installable and opens it fast on a weak shop-floor
// network. It caches only the app shell. Nothing from /api/ or the voice socket is cached or
// replayed: plant data and decisions always come live from the server.
const VERSION = "floorvox-v2";
const SHELL = [
  "/",
  "/index.html",
  "/console.html",
  "/manifest.webmanifest",
  "/static/css/app.css",
  "/static/js/app.js",
  "/static/js/ask.js",
  "/static/js/console.js",
  "/static/js/action-card.js",
  "/static/js/audio-capture-worklet.js",
  "/static/js/debug-report.js",
  "/static/js/mic-capture.js",
  "/static/js/pcm-player.js",
  "/static/js/pwa.js",
  "/static/js/tailwind-config.js",
  "/static/js/voice-client.js",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
];
// Styling and fonts come from CDNs; kept so the shell still looks right offline.
const CDN_HOSTS = ["cdn.tailwindcss.com", "fonts.googleapis.com", "fonts.gstatic.com"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((cache) => cache.addAll(SHELL)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return; // decisions (POST) always go to the server
  const url = new URL(request.url);
  if (url.origin === self.location.origin) {
    if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws")) return;
    // Network first, so a redeploy shows at once; the cached shell is the offline fallback.
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(VERSION).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() =>
          caches.match(request).then((hit) => hit || caches.match("/index.html")),
        ),
    );
    return;
  }
  if (CDN_HOSTS.includes(url.hostname)) {
    // Stale while revalidate for the CDN styling and fonts.
    event.respondWith(
      caches.open(VERSION).then((cache) =>
        cache.match(request).then((hit) => {
          const fresh = fetch(request)
            .then((response) => {
              cache.put(request, response.clone());
              return response;
            })
            .catch(() => hit);
          return hit || fresh;
        }),
      ),
    );
  }
});
