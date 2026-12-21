// SPDX-License-Identifier: MIT
// Cache only the coauthoring app shell; API requests are never cached.
"use strict";
const CACHE_NAME = "ozma-coauthor-v1";
const ASSETS = ["/", "/discussion.js", "/typing.js", "/review.js", "/offline.js", "/vault.js"];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(ASSETS)));
  self.skipWaiting();
});

self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(
    keys.filter(key => key.startsWith('ozma-coauthor-') && key !== CACHE_NAME).map(key => caches.delete(key))
  )));
  self.clients.claim();
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || !ASSETS.includes(url.pathname) || url.search || url.hash) return;
  event.respondWith(fetch(request).then(response => {
    if (response.ok) {
      const copy = response.clone();
      event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.put(request, copy)));
    }
    return response;
  }).catch(() => caches.open(CACHE_NAME).then(cache => cache.match(request))));
});
