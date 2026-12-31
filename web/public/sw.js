/* MediathekLoader Service Worker
 * Strategie: online-only-App mit Offline-App-Shell.
 *  - Navigation: network-first, Fallback auf gecachtes index.html
 *  - /assets/*, Icons, Manifest: cache-first (gehashte Bundles sind unveränderlich)
 *  - /api/* und non-GET: niemals cachen
 *  - Alte Cache-Versionen werden beim Aktivieren gelöscht
 */
const VERSION = "ml-v1";
const SHELL_CACHE = `${VERSION}-shell`;
const ASSET_CACHE = `${VERSION}-assets`;
const SHELL_URLS = [
  "/",
  "/manifest.webmanifest",
  "/favicon.svg",
  "/apple-touch-icon.png",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
  "/icons/icon-512-maskable.png",
];

const OFFLINE_HTML = `<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>MediathekLoader – offline</title>
<style>
  body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0d1117;color:#e9eff6;font-family:system-ui,sans-serif;padding:24px;text-align:center}
  main{max-width:420px}h1{font-size:20px;margin:0 0 8px}p{color:#93a0b1;line-height:1.5}
  button{margin-top:16px;padding:10px 16px;border-radius:8px;border:0;background:#2a7ad9;color:#fff;font-size:15px;cursor:pointer}
</style></head>
<body><main><h1>Offline</h1>
<p>MediathekLoader ist gerade nicht erreichbar. Downloads und Suche brauchen den Server im Heimnetz.</p>
<button onclick="location.reload()">Erneut versuchen</button></main></body></html>`;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then((cache) => Promise.allSettled(SHELL_URLS.map((url) => cache.add(url))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  let url;
  try {
    url = new URL(req.url);
  } catch {
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // API nie cachen

  // Navigation: immer zuerst Netz, damit neue Chunk-Hashes ankommen.
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put("/", copy));
          }
          return res;
        })
        .catch(async () => {
          const cached = (await caches.match("/")) || (await caches.match(req, { ignoreSearch: true }));
          if (cached) return cached;
          return new Response(OFFLINE_HTML, {
            status: 503,
            headers: { "Content-Type": "text/html; charset=utf-8" },
          });
        })
    );
    return;
  }

  const isStatic =
    url.pathname.startsWith("/assets/") ||
    url.pathname.startsWith("/icons/") ||
    url.pathname === "/manifest.webmanifest" ||
    url.pathname === "/favicon.svg" ||
    url.pathname === "/apple-touch-icon.png";

  if (isStatic) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((res) => {
          if (res && res.ok && res.type === "basic") {
            const copy = res.clone();
            caches.open(ASSET_CACHE).then((cache) => cache.put(req, copy));
          }
          return res;
        });
      })
    );
    return;
  }

  // Sonstige same-origin GETs: network-first mit Cache-Fallback.
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.ok && res.type === "basic") {
          const copy = res.clone();
          caches.open(ASSET_CACHE).then((cache) => cache.put(req, copy));
        }
        return res;
      })
      .catch(() => caches.match(req))
  );
});
