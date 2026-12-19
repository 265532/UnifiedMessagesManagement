// PROD-14 批量选择与结果回显纯逻辑单测（node --test，离线、无网络、无浏览器）。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ACTION_LABELS,
  BATCH_LABELS,
  MAX_BATCH_SIZE,
  RESULT_LABELS,
  UNIGNORE_LABEL,
  actionableIds,
  chunk,
  keepVisible,
  mergeIgnored,
  partitionIgnored,
  summarize,
  toggleAll,
  toggleId,
} from "./select.js";

const ROWS = [
  { message_id: 1, status: "stored" },
  { message_id: 2, status: "displayed" },
  { message_id: 3, status: "send_failed" },
  { message_id: 4, status: "replied" },
  { message_id: 5, status: "dead" },
];

test("三个批量动作都有中文标签", () => {
  assert.deepEqual(Object.keys(BATCH_LABELS), ["process", "retry", "ignore"]);
  assert.equal(BATCH_LABELS.process, "批量已处理");
  assert.equal(BATCH_LABELS.ignore, "批量忽略");
});

test("toggleId 增删互逆且不修改入参", () => {
  const base = new Set([1]);
  const added = toggleId(base, 2);
  assert.deepEqual([...added].sort(), [1, 2]);
  assert.deepEqual([...base], [1]);
  assert.deepEqual([...toggleId(added, 2)], [1]);
});

test("toggleAll 未全选则补齐，已全选则清空这批", () => {
  const partial = toggleAll(new Set([1]), [1, 2, 3]);
  assert.deepEqual([...partial].sort(), [1, 2, 3]);
  const cleared = toggleAll(partial, [1, 2, 3]);
  assert.equal(cleared.size, 0);
});

test("toggleAll 只影响可见 id，保留其他已选", () => {
  const next = toggleAll(new Set([9]), [1, 2]);
  assert.deepEqual([...next].sort(), [1, 2, 9]);
  assert.equal(toggleAll(new Set(), []).size, 0);
});

test("keepVisible 丢弃已不在列表里的选择", () => {
  const next = keepVisible(new Set([1, 2, 9]), [2, 3]);
  assert.deepEqual([...next], [2]);
});

test("chunk 按上限切片，空列表返回空", () => {
  const ids = Array.from({ length: 205 }, (_, index) => index + 1);
  const parts = chunk(ids);
  assert.deepEqual(parts.map((part) => part.length), [100, 100, 5]);
  assert.equal(MAX_BATCH_SIZE, 100);
  assert.deepEqual(chunk([]), []);
  assert.deepEqual(chunk([1, 2, 3], 2), [[1, 2], [3]]);
  assert.deepEqual(chunk([1, 2], 0), [[1], [2]]);
});

test("actionableIds 按动作入口态计数，与后端判定一致", () => {
  const selected = new Set([1, 2, 3, 4, 5]);
  assert.deepEqual(actionableIds(selected, ROWS, "process"), [1, 2]);
  assert.deepEqual(actionableIds(selected, ROWS, "retry"), [3]);
  assert.deepEqual(actionableIds(selected, ROWS, "ignore"), [1, 2, 3, 4, 5]);
});

test("actionableIds 忽略动作排除已忽略，未知 id 与未知动作不计数", () => {
  const selected = new Set([1, 2, 99]);
  assert.deepEqual(actionableIds(selected, ROWS, "ignore", new Set([1])), [2]);
  assert.deepEqual(actionableIds(selected, ROWS, "process"), [1, 2]);
  assert.deepEqual(actionableIds(selected, ROWS, "unknown"), []);
  assert.deepEqual(actionableIds(new Set(), ROWS, "process"), []);
});

test("取消忽略是忽略的逆动作，只对已忽略条目计数", () => {
  const selected = new Set([1, 2, 3]);
  const ignored = new Set([2, 3]);
  assert.deepEqual(actionableIds(selected, ROWS, "unignore", ignored), [2, 3]);
  assert.deepEqual(actionableIds(selected, ROWS, "unignore", new Set()), []);
  assert.equal(UNIGNORE_LABEL, "取消忽略");
  assert.equal(ACTION_LABELS.unignore, "取消忽略");
  assert.equal(ACTION_LABELS.process, BATCH_LABELS.process);
  assert.equal(RESULT_LABELS.unignored, "已取消忽略");
  assert.deepEqual(actionableIds(selected, ROWS, "ignore", ignored), [1]);
});

test("summarize 逐条回显成功与失败，并给出中文结果标签", () => {
  const view = summarize({
    action: "process",
    results: [
      { message_id: 1, result: "processed", reason: null },
      { message_id: 2, result: "already", reason: null },
      { message_id: 3, result: "rejected", reason: "当前状态 send_failed 不支持标记已处理" },
      { message_id: 99, result: "not_found", reason: "消息不存在" },
    ],
  });
  assert.equal(view.total, 4);
  assert.equal(view.succeeded, 2);
  assert.equal(view.failed, 2);
  assert.deepEqual(view.lines.map((line) => line.label), ["已处理", "无需变更", "被拒绝", "消息不存在"]);
  assert.deepEqual(view.lines.map((line) => line.ok), [true, true, false, false]);
  assert.equal(view.lines[2].reason, "当前状态 send_failed 不支持标记已处理");
  assert.equal(view.lines[0].reason, "");
});

test("summarize 对缺失结果与未知结果码保持诚实", () => {
  assert.deepEqual(summarize(null), { total: 0, succeeded: 0, failed: 0, lines: [] });
  const view = summarize({ results: [{ message_id: 7, result: "weird" }] });
  assert.equal(view.failed, 1);
  assert.equal(view.lines[0].label, "weird");
  assert.equal(RESULT_LABELS.ignored, "已忽略");
  assert.equal(RESULT_LABELS.ok, "已读取");
});

test("mergeIgnored 按逐条结果增删标记，不修改入参", () => {
  const base = new Set([1]);
  const next = mergeIgnored(base, [
    { message_id: 2, ignored: true },
    { message_id: 1, ignored: false },
    { message_id: 3 },
  ]);
  assert.deepEqual([...next], [2]);
  assert.deepEqual([...base], [1]);
  assert.equal(mergeIgnored(base, null).size, 1);
});

test("partitionIgnored 默认隐藏已忽略，切换后只留已忽略", () => {
  const ignored = new Set([2, 5]);
  assert.deepEqual(partitionIgnored(ROWS, ignored, false).map((row) => row.message_id), [1, 3, 4]);
  assert.deepEqual(partitionIgnored(ROWS, ignored, true).map((row) => row.message_id), [2, 5]);
  assert.deepEqual(partitionIgnored(ROWS, new Set(), false).length, 5);
  assert.deepEqual(partitionIgnored(null, ignored, false), []);
});