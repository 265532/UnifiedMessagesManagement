// ENH-01 离线单测：theme / density / motion / fallback 四类偏好与降级分支。
// 全部用注入的假 storage / 假 root，无网络调用、无真实浏览器依赖。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  STORAGE_KEY, DEFAULTS, THEMES, DENSITIES,
  normalizePrefs, fallback, loadPrefs, savePrefs, applyPrefs, nextTheme,
} from "./prefs.js";

function fakeStorage(initial) {
  const map = new Map(initial === undefined ? [] : [[STORAGE_KEY, initial]]);
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, value),
    read: () => (map.has(STORAGE_KEY) ? map.get(STORAGE_KEY) : null),
  };
}

test("theme 默认深色且可枚举", () => {
  assert.equal(DEFAULTS.theme, "dark");
  assert.deepEqual(THEMES, ["dark", "light"]);
});

test("theme 切换在双主题间往返", () => {
  assert.equal(nextTheme("dark"), "light");
  assert.equal(nextTheme("light"), "dark");
  assert.equal(nextTheme("unknown"), "light");
});

test("density 三种取值均被接受", () => {
  for (const value of DENSITIES) {
    assert.equal(normalizePrefs({ density: value }).density, value);
  }
  assert.notEqual(DEFAULTS.density, undefined);
});

test("density 非法值回落 standard", () => {
  assert.equal(normalizePrefs({ density: "huge" }).density, "standard");
});

test("motion 布尔开与关都保留", () => {
  assert.equal(normalizePrefs({ motion: false }).motion, false);
  assert.equal(normalizePrefs({ motion: true }).motion, true);
});

test("motion 非布尔回落 true", () => {
  assert.equal(normalizePrefs({ motion: "off" }).motion, true);
});

test("fallback 解析损坏 JSON 与 null 均回落默认", () => {
  assert.deepEqual(fallback("{not-json"), DEFAULTS);
  assert.deepEqual(fallback(null), DEFAULTS);
  assert.deepEqual(fallback(42), DEFAULTS);
});

test("fallback 无 storage 时 loadPrefs 不抛错且回落默认", () => {
  assert.deepEqual(loadPrefs(null), DEFAULTS);
});

test("loadPrefs 从 storage 读取合法 theme", () => {
  const store = fakeStorage(JSON.stringify({ theme: "light", density: "compact", motion: false }));
  assert.deepEqual(loadPrefs(store), { theme: "light", density: "compact", motion: false });
});

test("loadPrefs 遇损坏 storage 内容时 fallback", () => {
  assert.deepEqual(loadPrefs(fakeStorage("oops")), DEFAULTS);
});

test("savePrefs 往返且只写规范化字段", () => {
  const store = fakeStorage();
  const saved = savePrefs({ theme: "light", density: "compact", motion: false, extra: 1 }, store);
  assert.deepEqual(saved, { theme: "light", density: "compact", motion: false });
  assert.deepEqual(JSON.parse(store.read()), saved);
  assert.deepEqual(loadPrefs(store), saved);
});

test("savePrefs 在 storage 抛错时静默降级且不阻断", () => {
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.deepEqual(savePrefs({ theme: "light" }, broken), { ...DEFAULTS, theme: "light" });
  assert.deepEqual(loadPrefs(broken), DEFAULTS);
});

test("applyPrefs 写 data-theme / data-density / data-motion", () => {
  const root = { dataset: {} };
  applyPrefs({ theme: "light", density: "compact", motion: false }, root);
  assert.deepEqual(root.dataset, { theme: "light", density: "compact", motion: "off" });
});

test("applyPrefs 无 root 不抛错且返回规范化偏好（无回归）", () => {
  assert.deepEqual(applyPrefs({ theme: "dark" }, null), DEFAULTS);
  assert.equal(STORAGE_KEY, "umm-ui-prefs");
});
