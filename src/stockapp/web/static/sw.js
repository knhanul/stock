/* 공개 정적 자산만 보관한다. API·인증·HTML은 저장하지 않는다. */
const CACHE_PREFIX = "story-stock-static-";
const CACHE_NAME = CACHE_PREFIX + "v1";
const PUBLIC_FILES = new Set([
  "/manifest.webmanifest",
  "/favicon.ico",
  "/apple-touch-icon.png",
  "/pwa-192x192.png",
  "/pwa-512x512.png",
  "/pwa-maskable-512x512.png"
]);

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await Promise.all(["/pwa-192x192.png", "/pwa-512x512.png"].map(async (path) => {
      const response = await fetch(path, { cache: "no-cache", credentials: "omit" });
      if (cacheable(response)) await cache.put(path, response);
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME).map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

function cacheable(response) {
  if (!response || !response.ok || response.status !== 200 || response.type !== "basic" || response.redirected) return false;
  const type = (response.headers.get("content-type") || "").toLowerCase();
  const control = (response.headers.get("cache-control") || "").toLowerCase();
  if (!type || type.includes("text/html") || type.includes("application/xhtml")) return false;
  if (control.includes("no-store") || control.includes("private")) return false;
  return true;
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  const path = url.pathname;

  // API와 인증 요청은 브라우저가 네트워크로 직접 처리한다.
  if (path === "/api" || path.startsWith("/api/") || path === "/auth" || path.startsWith("/auth/") ||
      path.startsWith("/login") || path.startsWith("/logout") || path.startsWith("/oauth") ||
      path === "/docs" || path.startsWith("/docs/") || path === "/redoc" || path === "/openapi.json" ||
      path === "/sw.js" || request.headers.has("authorization") || request.headers.has("range")) return;

  if (request.mode === "navigate" || request.destination === "document" || path.endsWith(".html")) {
    event.respondWith((async () => {
      try {
        return await fetch(request);
      } catch (_) {
        return new Response(
          '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>이야기가 있는 스톡</title></head><body style="font-family:sans-serif;background:#f2f0eb;color:#2d304f;padding:32px"><h1>인터넷 연결을 확인해 주세요</h1><p>연결되면 최신 시장 이야기를 볼 수 있습니다.</p><a href="">다시 시도</a></body></html>',
          { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } }
        );
      }
    })());
    return;
  }

  const isAsset = path.startsWith("/assets/") && /\.(?:js|css|svg|png|jpe?g|webp|gif|ico|woff2?|ttf)$/i.test(path);
  if (!isAsset && !PUBLIC_FILES.has(path)) return;

  event.respondWith((async () => {
    try {
      const response = await fetch(request);
      if (cacheable(response)) {
        const copy = response.clone();
        event.waitUntil((async () => {
          try {
            const cache = await caches.open(CACHE_NAME);
            await cache.put(request, copy);
            const keys = await cache.keys();
            if (keys.length > 60) await Promise.all(keys.slice(0, keys.length - 60).map((key) => cache.delete(key)));
          } catch (_) { /* 저장 공간이 없어도 네트워크 응답은 그대로 사용한다. */ }
        })());
      }
      return response;
    } catch (error) {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(request);
      if (cached) return cached;
      throw error;
    }
  })());
});
