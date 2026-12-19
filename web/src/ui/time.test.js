// formatTime / fullTime 纯逻辑单测（node --test）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { formatTime, fullTime } from "./time.js";

test("空值返回空串", () => {
  assert.equal(formatTime(""), "");
  assert.equal(formatTime(null), "");
  assert.equal(fullTime(null), "");
});

test("非法输入截断返回，不抛错", () => {
  assert.equal(formatTime("not-a-date"), "not-a-date");
  assert.equal(formatTime("2026-12-17T10:06:53.337000+00:00-broken-extra"), "2026-12-17T10:06");
});

test("今天 / 昨天 / 更早 三段相对格式", () => {
  const now = new Date();
  const today = new Date(now.getTime() - 60000);
  const yesterday = new Date(now.getTime() - 86400000);
  const older = new Date(now.getTime() - 5 * 86400000);
  assert.match(formatTime(today.toISOString()), /^今天 \d{2}:\d{2}$/);
  assert.match(formatTime(yesterday.toISOString()), /^昨天 \d{2}:\d{2}$/);
  assert.match(formatTime(older.toISOString()), /^\d{2}\/\d{2} \d{2}:\d{2}$|^\d{2}-\d{2} \d{2}:\d{2}$/);
});

test("fullTime 原样保留完整 ISO", () => {
  const iso = "2026-12-17T10:06:53.337000+00:00";
  assert.equal(fullTime(iso), iso);
});