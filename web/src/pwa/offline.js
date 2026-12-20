// PROD-19 离线能力：未发送回复草稿本地持久化 + Cache Storage 镜像 + Service Worker 注册。
// SW 的静态资源/导航离线回退在 web/public/sw.js；这里只负责页面侧（不碰任何平台凭据）。

export const DRAFT_KEY_PREFIX = "umm.draft.";
export const DRAFT_CACHE = "umm-drafts-v1";
export const STATIC_CACHE = "umm-shell-v1";
export const SERVICE_WORKER_URL = "/sw.js";

export function draftKey(messageId) {
  return `${DRAFT_KEY_PREFIX}${messageId}`;
}

export function draftPath(messageId) {
  return `/__drafts/${encodeURIComponent(String(messageId))}`;
}

function defaultStorage() {
  try {
    return typeof localStorage !== "undefined" ? localStorage : null;
  } catch {
    return null;
  }
}

export function readDraft(messageId, storage) {
  const store = storage || defaultStorage();
  if (!store || messageId === null || messageId === undefined) return "";
  try {
    return store.getItem(draftKey(messageId)) || "";
  } catch {
    return "";
  }
}

// 把草稿镜像进 Cache Storage（与 Service Worker 共用 DRAFT_CACHE）；断网时 SW 可从该缓存读。
export async function mirrorDraft(messageId, text) {
  if (messageId === null || messageId === undefined) return false;
  if (typeof caches === "undefined") return false;
  try {
    const cache = await caches.open(DRAFT_CACHE);
    if (text) {
      const payload = JSON.stringify({ message_id: messageId, text: String(text) });
      await cache.put(
        draftPath(messageId),
        new Response(payload, { headers: { "Content-Type": "application/json; charset=utf-8" } }),
      );
    } else {
      await cache.delete(draftPath(messageId));
    }
    return true;
  } catch {
    return false;
  }
}

// localStorage 同步写入（刷新/断网可读），并尽力镜像到 Cache Storage。
export function saveDraft(messageId, text, storage) {
  const store = storage || defaultStorage();
  const value = text == null ? "" : String(text);
  let saved = false;
  if (store && messageId !== null && messageId !== undefined) {
    try {
      if (value) store.setItem(draftKey(messageId), value);
      else store.removeItem(draftKey(messageId));
      saved = true;
    } catch {
      saved = false;
    }
  }
  mirrorDraft(messageId, value);
  return saved;
}

export function clearStoredDraft(messageId, storage) {
  return saveDraft(messageId, "", storage);
}

export function registerServiceWorker(container) {
  const nav = container === undefined
    ? (typeof navigator !== "undefined" ? navigator : null)
    : container;
  if (!nav || !nav.serviceWorker || typeof nav.serviceWorker.register !== "function") return false;
  try {
    const pending = nav.serviceWorker.register(SERVICE_WORKER_URL);
    if (pending && typeof pending.catch === "function") pending.catch(() => {});
    return true;
  } catch {
    return false;
  }
}
