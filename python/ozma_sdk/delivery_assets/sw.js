"use strict";
const CACHE =
  "ozma-public-static-" +
  FILES.map((s) => s.split("/")[2].slice(0, 12)).join("-");
const OFFLINE = "/offline.html";
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll([OFFLINE, ...FILES]))
      .then(() => self.skipWaiting()),
  );
});
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter(
              (key) => key.startsWith("ozma-public-static-") && key !== CACHE,
            )
            .map((key) => caches.delete(key)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});
function contentAddressed(url) {
  return FILES.includes(url.pathname) && !url.search;
}
self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (request.mode === "navigate") {
    // Let the browser handle the Basic challenge on a fresh navigation. A
    // service-worker fetch cannot prompt. Never serve offline data on denial.
    if (url.pathname === "/login" && url.search === "?reauth=1") return;
    event.respondWith(
      fetch(request).then(
        (response) => {
          if (url.pathname === "/login" && response.status === 401)
            return Response.redirect(
              new URL("/login?reauth=1", self.location.origin),
              303,
            );
          return response;
        },
        () => caches.match(OFFLINE),
      ),
    );
    return;
  }
  if (!contentAddressed(url)) return;
  event.respondWith(
    (async () => {
      const cache = await caches.open(CACHE);
      const cached = await cache.match(request);
      if (cached) return cached;
      const response = await fetch(request);
      if (response.ok && response.type === "basic")
        await cache.put(request, response.clone());
      return response;
    })(),
  );
});
