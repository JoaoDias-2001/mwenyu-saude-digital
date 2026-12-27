/* MWENYU Saúde Digital — Service Worker (CP08)
 * Política de cache estrita:
 * - Cache First apenas para assets estáticos versionados (/static/, /manifest.webmanifest)
 * - Network First com fallback /offline apenas para / e /offline
 * - Network Only OBRIGATÓRIO para todas as rotas autenticadas, clínicas, APIs, QR e epidemiologia
 * - Nunca armazena respostas com Cache-Control: no-store / private ou Set-Cookie
 * - A limpeza de caches antigas NUNCA toca em IndexedDB (fila de operações preservada)
 */

"use strict";

const APP_CACHE_VERSION = "mwenyu-static-v1.0.0";
const OFFLINE_FALLBACK_URL = "/offline";

const PRECACHE_ASSETS = [
  OFFLINE_FALLBACK_URL,
  "/manifest.webmanifest",
  "/static/vendor/bootstrap/bootstrap.min.css",
  "/static/vendor/bootstrap/bootstrap.bundle.min.js",
  "/static/vendor/htmx/htmx.min.js",
  "/static/img/mwenyu-icon.svg",
  "/static/pwa/icon-192.png",
  "/static/pwa/icon-512.png",
  "/static/js/offline/crypto-store.js",
  "/static/js/offline/db.js",
  "/static/js/offline/outbox.js",
  "/static/js/offline/sync-engine.js",
  "/static/js/offline/ui-sync.js",
  "/static/js/offline/pwa-bootstrap.js",
];

// Rotas sensíveis: NUNCA armazenadas em Cache API (CT-OFF-17)
const NO_CACHE_PREFIXES = [
  "/api/",
  "/auth",
  "/profile",
  "/patient",
  "/professional",
  "/admin",
  "/triage",
  "/appointments",
  "/vaccination",
  "/epidemiology",
];

function isSensitivePath(pathname) {
  return NO_CACHE_PREFIXES.some(function (prefix) {
    return pathname === prefix || pathname.startsWith(prefix);
  });
}

function isStaticAssetPath(pathname) {
  return pathname.startsWith("/static/") || pathname === "/manifest.webmanifest";
}

function isSafeToCacheResponse(response) {
  if (!response || !response.ok || response.status !== 200) {
    return false;
  }
  if (response.type !== "basic") {
    return false;
  }
  const cacheControl = (response.headers.get("Cache-Control") || "").toLowerCase();
  if (cacheControl.includes("no-store") || cacheControl.includes("private")) {
    return false;
  }
  if (response.headers.has("Set-Cookie")) {
    return false;
  }
  return true;
}

self.addEventListener("install", function (event) {
  event.waitUntil(
    caches.open(APP_CACHE_VERSION).then(function (cache) {
      return Promise.allSettled(
        PRECACHE_ASSETS.map(function (assetUrl) {
          return fetch(assetUrl, { cache: "reload" })
            .then(function (resp) {
              if (isSafeToCacheResponse(resp)) {
                return cache.put(assetUrl, resp);
              }
              return null;
            })
            .catch(function () {
              return null;
            });
        })
      );
    })
  );
});

self.addEventListener("activate", function (event) {
  // Remove apenas caches HTTP obsoletas; IndexedDB nunca é apagado aqui
  event.waitUntil(
    caches
      .keys()
      .then(function (keys) {
        return Promise.all(
          keys
            .filter(function (key) {
              return key !== APP_CACHE_VERSION;
            })
            .map(function (oldKey) {
              return caches.delete(oldKey);
            })
        );
      })
      .then(function () {
        return self.clients.claim();
      })
  );
});

self.addEventListener("message", function (event) {
  if (!event.data || typeof event.data !== "object") {
    return;
  }
  if (event.data.type === "SKIP_WAITING") {
    self.skipWaiting();
  }
});

// Melhoria progressiva para Background Sync (sem depender exclusivamente dele)
self.addEventListener("sync", function (event) {
  if (event.tag === "mwenyu-outbox-sync") {
    event.waitUntil(
      self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (clients) {
        clients.forEach(function (client) {
          client.postMessage({ type: "MW_TRIGGER_SYNC" });
        });
      })
    );
  }
});

self.addEventListener("fetch", function (event) {
  const request = event.request;
  if (request.method !== "GET") {
    return;
  }

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // 1. Rotas sensíveis / clínicas / APIs -> NETWORK ONLY (zero cache)
  if (isSensitivePath(url.pathname)) {
    event.respondWith(
      fetch(request).catch(function () {
        if (request.mode === "navigate") {
          return caches.match(OFFLINE_FALLBACK_URL);
        }
        return new Response(
          JSON.stringify({ detail: "Sem ligação ao servidor. Operação requer conectividade." }),
          {
            status: 503,
            headers: {
              "Content-Type": "application/json; charset=utf-8",
              "Cache-Control": "no-store, private",
            },
          }
        );
      })
    );
    return;
  }

  // 2. Assets estáticos versionados -> CACHE FIRST com preenchimento seguro
  if (isStaticAssetPath(url.pathname)) {
    event.respondWith(
      caches.match(request).then(function (cached) {
        if (cached) {
          return cached;
        }
        return fetch(request).then(function (networkResp) {
          if (isSafeToCacheResponse(networkResp)) {
            const clone = networkResp.clone();
            caches.open(APP_CACHE_VERSION).then(function (cache) {
              cache.put(request, clone);
            });
          }
          return networkResp;
        });
      })
    );
    return;
  }

  // 3. Rotas públicas de shell (/ e /offline) -> NETWORK FIRST com fallback /offline
  if (url.pathname === "/" || url.pathname === OFFLINE_FALLBACK_URL) {
    event.respondWith(
      fetch(request)
        .then(function (networkResp) {
          if (isSafeToCacheResponse(networkResp)) {
            const clone = networkResp.clone();
            caches.open(APP_CACHE_VERSION).then(function (cache) {
              cache.put(request, clone);
            });
          }
          return networkResp;
        })
        .catch(function () {
          return caches.match(request).then(function (cached) {
            return cached || caches.match(OFFLINE_FALLBACK_URL);
          });
        })
    );
  }
});
