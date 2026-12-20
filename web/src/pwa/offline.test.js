// PROD-19 草稿持久化 / Service Worker 注册辅助逻辑单测（node --test）。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DRAFT_CACHE,
  DRAFT_KEY_PREFIX,
  SERVICE_WORKER_URL,
  STATIC_CACHE,
  clearStoredDraft,
  draftKey,
  draftPath,
  mirrorDraft,
  readDraft,
  registerServiceWorker,
  saveDraft,
} from "./offline.js";

function fakeStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

test("草稿键与缓存路径按消息 id 隔离，SW 路径与缓存名与 sw.js 同口径", () => {
  assert.equal(draftKey(42), `${DRAFT_KEY_PREFIX}42`);
  assert.equal(draftPath(42), "/__drafts/42");
  assert.equal(draftKey(42) === draftKey(43), false);
  assert.equal(SERVICE_WORKER_URL, "/sw.js");
  assert.equal(STATIC_CACHE, "umm-shell-v1");
  assert.equal(DRAFT_CACHE, "umm-drafts-v1");
});

test("readDraft 空存储返回空串，saveDraft 后可按消息恢复，空串会移除草稿", () => {
  const storage = fakeStorage();
  assert.equal(readDraft(7, storage), "");
  assert.equal(saveDraft(7, "已收到，稍后回复", storage), true);
  assert.equal(readDraft(7, storage), "已收到，稍后回复");
  assert.equal(readDraft(8, storage), "", "不同消息的草稿互不串扰");
  saveDraft(7, "", storage);
  assert.equal(readDraft(7, storage), "");
  saveDraft(9, "第二条", storage);
  clearStoredDraft(9, storage);
  assert.equal(readDraft(9, storage), "");
});

test("readDraft/saveDraft 对缺失或抛错的存储静默降级，不阻断输入", () => {
  assert.equal(readDraft(7, {}), "");
  const broken = {
    getItem() { throw new Error("blocked"); },
    setItem() { throw new Error("blocked"); },
    removeItem() { throw new Error("blocked"); },
  };
  assert.equal(readDraft(7, broken), "");
  assert.equal(saveDraft(7, "草稿", broken), false);
  assert.equal(saveDraft(null, "草稿", fakeStorage()), false);
  assert.equal(readDraft(null, fakeStorage()), "");
});

test("mirrorDraft 把草稿写入 Cache Storage 的 /__drafts/<id>，清空时删除（无 caches 环境返回 false）", async () => {
  const saved = globalThis.caches;
  try {
    delete globalThis.caches;
    assert.equal(await mirrorDraft(5, "hi"), false);
  } finally {
    if (saved !== undefined) globalThis.caches = saved;
  }

  const store = new Map();
  globalThis.caches = {
    open: async (name) => ({
      put: async (key, response) => { store.set(`${name}:${key}`, response); },
      delete: async (key) => store.delete(`${name}:${key}`),
    }),
  };
  try {
    assert.equal(await mirrorDraft(5, "未发送草稿"), true);
    const cached = store.get(`${DRAFT_CACHE}:/__drafts/5`);
    assert.ok(cached);
    assert.equal((await cached.json()).text, "未发送草稿");
    assert.equal(await mirrorDraft(5, ""), true);
    assert.equal(store.has(`${DRAFT_CACHE}:/__drafts/5`), false);
    assert.equal(await mirrorDraft(null, "x"), false);
  } finally {
    delete globalThis.caches;
    if (saved !== undefined) globalThis.caches = saved;
  }
});

test("registerServiceWorker：无容器/无 serviceWorker 返回 false，有则注册 /sw.js", () => {
  assert.equal(registerServiceWorker(null), false);
  assert.equal(registerServiceWorker({}), false);
  const calls = [];
  const ok = registerServiceWorker({
    serviceWorker: {
      register: (url) => {
        calls.push(url);
        return Promise.resolve({});
      },
    },
  });
  assert.equal(ok, true);
  assert.deepEqual(calls, ["/sw.js"]);

  const rejected = registerServiceWorker({
    serviceWorker: { register: () => Promise.reject(new Error("blocked")) },
  });
  assert.equal(rejected, true, "注册被拒不应同步抛错");

  const throwing = registerServiceWorker({
    serviceWorker: { register: () => { throw new Error("boom"); } },
  });
  assert.equal(throwing, false);
});
