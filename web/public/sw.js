/* PROD-19 Service Worker：缓存静态资源与未发送回复草稿，断网时可读缓存。
 *
 * 红线：
 * - /api/、/ws/、/webhooks/ 一律不拦截、不缓存（消息正文、会话、凭据等敏感数据只走网络）；
 * - 仅缓存同源 GET 的静态资源与页面外壳；草稿只存用户本机浏览器缓存（/__drafts/），
 *   不上传任何服务器；离线时页面仍可读缓存与本地草稿，网络恢复后由页面自行重试。
 * - 缓存名与 web/src/pwa/offline.js 的 STATIC_CACHE / DRAFT_CACHE 保持一致。
 */

const VERSION = "v1";
const STATIC_CACHE = `umm-shell-${VERSION}`;
const DRAFT_CACHE = "umm-drafts-v1";
const PRECACHE_URLS = [
  "/",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(STATIC_CACHE);
    for (const url of PRECACHE_URLS) {
      try {
        await cache.add(url);
      } catch (error) {
        // 单个资源缺失不阻断安装（例如离线重建的旧构建）；运行时仍会按需缓存。
      }
    }
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    const keep = new Set([STATIC_CACHE, DRAFT_CACHE]);
    await Promise.all(keys.filter((key) => !keep.has(key)).map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

function isPrivatePath(pathname) {
  return (
    pathname.startsWith("/api/") ||
    pathname.startsWith("/ws/") ||
    pathname.startsWith("/webhooks/")
  );
}

async function readDraftFromCache(request) {
  const cache = await caches.open(DRAFT_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  return new Response(JSON.stringify({ detail: "draft_not_cached" }), {
    status: 404,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

async function putDraft(messageId, text) {
  const cache = await caches.open(DRAFT_CACHE);
  const path = `/__drafts/${encodeURIComponent(String(messageId))}`;
  if (!text) {
    await cache.delete(path);
    return;
  }
  const payload = JSON.stringify({ message_id: messageId, text: String(text) });
  await cache.put(path, new Response(payload, {
    headers: { "Content-Type": "application/json; charset=utf-8" },
  }));
}

function offlineFallback() {
  const html = [
    '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    "<title>离线 · 统一消息管理</title></head><body>",
    "<h1>当前处于离线状态</h1>",
    "<p>这个页面还没有被缓存。请恢复网络后刷新重试；已保存的回复草稿仍在本机，不会丢失。</p>",
    "</body></html>",
  ].join("");
  return new Response(html, {
    status: 200,
    headers: { "Content-Type": "text/html; charset=utf-8" },
  });
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (isPrivatePath(url.pathname)) return;

  if (url.pathname.startsWith("/__drafts/")) {
    event.respondWith(readDraftFromCache(request));
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const fresh = await fetch(request);
        if (fresh && fresh.ok) {
          const cache = await caches.open(STATIC_CACHE);
          cache.put("/", fresh.clone());
        }
        return fresh;
      } catch (error) {
        const cache = await caches.open(STATIC_CACHE);
        const cached = await cache.match("/");
        return cached || offlineFallback();
      }
    })());
    return;
  }

  event.respondWith((async () => {
    const cache = await caches.open(STATIC_CACHE);
    const cached = await cache.match(request);
    if (cached) return cached;
    try {
      const fresh = await fetch(request);
      if (fresh && fresh.status === 200 && fresh.type === "basic") {
        cache.put(request, fresh.clone());
      }
      return fresh;
    } catch (error) {
      return cached || Response.error();
    }
  })());
});

self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "umm:draft.save" && data.messageId !== undefined) {
    event.waitUntil(putDraft(data.messageId, data.text || ""));
  }
  if (data.type === "umm:draft.clear" && data.messageId !== undefined) {
    event.waitUntil(putDraft(data.messageId, ""));
  }
  if (data.type === "umm:skip-waiting") {
    event.waitUntil(self.skipWaiting());
  }
});
