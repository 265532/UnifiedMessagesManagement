// PROD-05 离线单测：node --test web/src/archive/filter.test.js
// 不发起网络调用；覆盖归档/活跃边界、时间闭区间、关键词与三类筛选、默认活跃视图。
import test from "node:test";
import assert from "node:assert/strict";
import { ARCHIVE_STATUSES, DEFAULT_VIEW, isArchived, inTimeRange, filterMessages } from "./filter.js";

const rows = [
  { message_id: 1, platform: "feishu", status: "stored", content_text: "告警 A", occurred_at: "2026-12-01T09:00:00+08:00" },
  { message_id: 2, platform: "dingtalk", status: "replied", content_text: "待回执 B", occurred_at: "2026-12-05T10:00:00+08:00" },
  { message_id: 3, platform: "feishu", status: "confirmed", content_text: "已确认 C", occurred_at: "2026-12-10T11:00:00+08:00" },
  { message_id: 4, platform: "dingtalk", status: "dead", content_text: "放弃 D", occurred_at: "2026-12-15T12:00:00+08:00" },
  { message_id: 5, platform: "feishu", status: "send_failed", content_text: "失败仍活跃 E", occurred_at: "2026-12-16T08:00:00+08:00" },
];

test("ARCHIVE_STATUSES 精确为 confirmed/dead", () => {
  assert.deepEqual(ARCHIVE_STATUSES, ["confirmed", "dead"]);
  assert.equal(DEFAULT_VIEW, "active");
});

test("isArchived 只按 status 判定，异常态仍属活跃", () => {
  assert.equal(isArchived(rows[2]), true);
  assert.equal(isArchived(rows[3]), true);
  assert.equal(isArchived(rows[4]), false);
  assert.equal(isArchived(null), false);
});

test('filterMessages 默认 "active" 视图只显示活跃消息', () => {
  const out = filterMessages(rows);
  assert.deepEqual(out.map((r) => r.message_id), [1, 2, 5]);
});

test("filterMessages \"archive\" 视图只显示 confirmed/dead", () => {
  const out = filterMessages(rows, { view: "archive" });
  assert.deepEqual(out.map((r) => r.message_id), [3, 4]);
});

test("活跃与归档互斥且并集覆盖全部消息", () => {
  const active = filterMessages(rows, { view: "active" });
  const archive = filterMessages(rows, { view: "archive" });
  assert.equal(active.length + archive.length, rows.length);
  assert.equal(active.some((r) => archive.includes(r)), false);
});

test("occurred_at 时间闭区间：单日边界命中", () => {
  const out = filterMessages(rows, { view: "archive", from: "2026-12-10", to: "2026-12-10" });
  assert.deepEqual(out.map((r) => r.message_id), [3]);
});

test("时间范围跨天命中与空结果", () => {
  assert.deepEqual(filterMessages(rows, { view: "archive", from: "2026-12-10", to: "2026-12-15" }).map((r) => r.message_id), [3, 4]);
  assert.equal(filterMessages(rows, { view: "archive", from: "2020-01-01", to: "2020-01-02" }).length, 0);
});

test("时间边界只设一端与未知 occurred_at 排除", () => {
  assert.deepEqual(filterMessages(rows, { view: "archive", from: "2026-12-15" }).map((r) => r.message_id), [4]);
  const unknown = [{ message_id: 9, status: "confirmed", occurred_at: "" }];
  assert.equal(filterMessages(unknown, { view: "archive", from: "2026-01-01" }).length, 0);
  assert.equal(filterMessages(unknown, { view: "archive" }).length, 1);
});

test("关键词筛选复用 content_text", () => {
  assert.deepEqual(filterMessages(rows, { keyword: "告警" }).map((r) => r.message_id), [1]);
  assert.deepEqual(filterMessages(rows, { view: "archive", keyword: "放弃" }).map((r) => r.message_id), [4]);
});

test("status/platform 与视图组合筛选", () => {
  assert.deepEqual(filterMessages(rows, { status: "replied", platform: "dingtalk" }).map((r) => r.message_id), [2]);
  assert.deepEqual(filterMessages(rows, { view: "archive", platform: "feishu" }).map((r) => r.message_id), [3]);
});

test("非法 view 与空数组 / 缺字段容错", () => {
  assert.deepEqual(filterMessages(rows, { view: "unknown" }).map((r) => r.message_id), [1, 2, 5]);
  assert.deepEqual(filterMessages(null), []);
  assert.deepEqual(filterMessages([null, undefined, {}]), [{}]);
});

test("inTimeRange 闭区间语义独立可测", () => {
  assert.equal(inTimeRange(rows[0], "2026-12-01", "2026-12-01"), true);
  assert.equal(inTimeRange(rows[0], "2026-12-02", "2026-12-03"), false);
  assert.equal(inTimeRange(rows[0]), true);
});
