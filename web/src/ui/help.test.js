// PROD-19 首次引导与快捷键纯逻辑单测（node --test）。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ONBOARD_STORAGE_KEY,
  ONBOARDING_STEPS,
  SHORTCUTS,
  isTypingTarget,
  markOnboardingSeen,
  resolveShortcut,
  shouldShowOnboarding,
} from "./help.js";

function fakeStorage(initial = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
  };
}

test("SHORTCUTS 清单覆盖命令面板/帮助/视图/刷新/关闭且字段齐全", () => {
  const ids = SHORTCUTS.map((item) => item.id);
  assert.deepEqual(ids, ["palette", "help", "views", "refresh", "escape"]);
  for (const item of SHORTCUTS) {
    assert.ok(item.keys.length >= 1);
    assert.ok(item.label.length > 0);
    assert.ok(item.hint.length > 0);
  }
});

test("ONBOARDING_STEPS 给出首次引导步骤，末步提示快捷键", () => {
  assert.ok(ONBOARDING_STEPS.length >= 3);
  for (const step of ONBOARDING_STEPS) {
    assert.ok(step.key && step.title && step.body);
  }
  assert.match(ONBOARDING_STEPS.at(-1).body, /\?/);
});

test("resolveShortcut: Ctrl+K / Cmd+K 打开命令面板（大小写不敏感）", () => {
  assert.deepEqual(resolveShortcut({ key: "k", ctrlKey: true }), { type: "palette" });
  assert.deepEqual(resolveShortcut({ key: "K", metaKey: true }), { type: "palette" });
  assert.equal(resolveShortcut({ key: "k" }), null);
});

test("resolveShortcut: ? 与 Shift+/ 打开帮助，输入框聚焦时不触发", () => {
  assert.deepEqual(resolveShortcut({ key: "?" }), { type: "help" });
  assert.deepEqual(resolveShortcut({ key: "/", shiftKey: true }), { type: "help" });
  assert.equal(resolveShortcut({ key: "?" }, { typing: true }), null);
});

test("resolveShortcut: Esc 任何时候都关闭弹层（含输入框聚焦）", () => {
  assert.deepEqual(resolveShortcut({ key: "Escape" }), { type: "close" });
  assert.deepEqual(resolveShortcut({ key: "Escape" }, { typing: true }), { type: "close" });
});

test("resolveShortcut: Alt+1..8 切视图、Alt+R 刷新，其他组合不响应", () => {
  assert.deepEqual(resolveShortcut({ key: "3", altKey: true }), { type: "view", index: 2 });
  assert.deepEqual(resolveShortcut({ key: "7", altKey: true }), { type: "view", index: 6 });
  assert.deepEqual(resolveShortcut({ key: "8", altKey: true }), { type: "view", index: 7 });
  assert.deepEqual(resolveShortcut({ key: "r", altKey: true }), { type: "refresh" });
  assert.equal(resolveShortcut({ key: "9", altKey: true }), null);
  assert.equal(resolveShortcut({ key: "1", altKey: true, ctrlKey: true }), null);
  assert.equal(resolveShortcut({ key: "x", altKey: true }), null);
});

test("resolveShortcut: 未登录只响应命令面板与关闭，不触发视图/帮助", () => {
  assert.deepEqual(resolveShortcut({ key: "k", ctrlKey: true }, { authenticated: false }), { type: "palette" });
  assert.equal(resolveShortcut({ key: "?" }, { authenticated: false }), null);
  assert.equal(resolveShortcut({ key: "1", altKey: true }, { authenticated: false }), null);
  assert.deepEqual(resolveShortcut({ key: "Escape" }, { authenticated: false }), { type: "close" });
  assert.equal(resolveShortcut(null), null);
});

test("isTypingTarget 识别输入类元素与 contentEditable", () => {
  assert.equal(isTypingTarget({ tagName: "INPUT" }), true);
  assert.equal(isTypingTarget({ tagName: "textarea" }), true);
  assert.equal(isTypingTarget({ tagName: "SELECT" }), true);
  assert.equal(isTypingTarget({ tagName: "DIV", isContentEditable: true }), true);
  assert.equal(isTypingTarget({ tagName: "DIV" }), false);
  assert.equal(isTypingTarget(null), false);
});

test("首次引导：未看过 → 显示；标记看过 → 不再显示；存储不可用 → 不反复打扰", () => {
  const storage = fakeStorage();
  assert.equal(shouldShowOnboarding(storage), true);
  assert.equal(markOnboardingSeen(storage), true);
  assert.equal(shouldShowOnboarding(storage), false);
  assert.equal(storage.getItem(ONBOARD_STORAGE_KEY), "1");

  const broken = {
    getItem() { throw new Error("storage disabled"); },
    setItem() { throw new Error("storage disabled"); },
  };
  assert.equal(shouldShowOnboarding(broken), false);
  assert.equal(markOnboardingSeen(broken), false);
});
