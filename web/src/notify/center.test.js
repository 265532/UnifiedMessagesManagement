// PROD-18 离线单测：node --test web/src/notify/center.test.js
// 不发起网络调用、不连真实平台；localStorage 用内存替身注入，覆盖四类提醒/去重/未读/已读持久化。
import test from "node:test";
import assert from "node:assert/strict";
import {
  CENTER_KINDS,
  CENTER_LABELS,
  MAX_ENTRIES,
  MAX_READ_KEYS,
  READ_STORAGE_KEY,
  RECEIPT_STATUSES,
  createNotificationCenter,
  entriesFromStats,
  entryFromEvent,
  excerpt,
  loadRead,
  markAllRead,
  markRead,
  mergeEntries,
  saveRead,
  unreadCount,
} from "./center.js";
import { EVENT_TO_REMINDER } from "./desktop.js";

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, String(value)); },
    dump: () => Object.fromEntries(map),
  };
}

function messageEvent(type, overrides = {}, cursor = 12) {
  return {
    type,
    cursor,
    data: {
      message: {
        message_id: 7,
        platform: "dingtalk",
        sender_name: "张三",
        content_text: "请确认发货清单",
        status: "stored",
        version: 1,
        occurred_at: "2026-12-19T10:00:00+08:00",
        ...overrides,
      },
    },
  };
}

test("center: 四类提醒齐全且共用桌面通知的事件映射表", () => {
  assert.deepEqual(CENTER_KINDS, ["new_message", "send_failed", "receipt_overdue", "receipt_pending"]);
  assert.deepEqual(Object.keys(CENTER_LABELS), CENTER_KINDS);
  assert.equal(EVENT_TO_REMINDER["message.created"], "new_message");
  assert.equal(EVENT_TO_REMINDER["message.send_failed"], "send_failed");
  assert.equal(EVENT_TO_REMINDER["message.status_changed"], "receipt_pending");
});

test("entryFromEvent: 新消息带发送人与正文摘要", () => {
  const entry = entryFromEvent(messageEvent("message.created"));
  assert.equal(entry.kind, "new_message");
  assert.equal(entry.messageId, 7);
  assert.equal(entry.key, "new_message:7:12");
  assert.match(entry.title, /张三/);
  assert.equal(entry.body, "请确认发货清单");
  assert.equal(entry.seq, 12);
});

test("entryFromEvent: 失败事件独立成类", () => {
  const entry = entryFromEvent(messageEvent("message.send_failed", { status: "send_failed" }, 20));
  assert.equal(entry.kind, "send_failed");
  assert.match(entry.title, /发送失败/);
});

test("entryFromEvent: 回执只认 replied / confirmed，其余流转不刷通知", () => {
  assert.deepEqual(RECEIPT_STATUSES, ["replied", "confirmed"]);
  for (const status of ["stored", "displayed", "processed", "replying", "send_failed"]) {
    assert.equal(entryFromEvent(messageEvent("message.status_changed", { status })), null);
  }
  const replied = entryFromEvent(messageEvent("message.status_changed", { status: "replied" }));
  assert.equal(replied.kind, "receipt_pending");
  assert.match(replied.title, /等待平台回执/);
  const confirmed = entryFromEvent(messageEvent("message.status_changed", { status: "confirmed" }));
  assert.match(confirmed.title, /已确认回执/);
});

test("entryFromEvent: 未映射事件与缺消息载荷返回 null", () => {
  assert.equal(entryFromEvent({ type: "connection.ready", cursor: 1 }), null);
  assert.equal(entryFromEvent({ type: "message.reply_accepted", cursor: 2 }), null);
  assert.equal(entryFromEvent({ type: "message.created", cursor: 3, data: {} }), null);
  assert.equal(entryFromEvent(null), null);
});

test("entriesFromStats: 超期只取服务端超期建议，其余建议不进通知", () => {
  const stats = {
    cursor: 30,
    suggestions: [
      { message_id: 1, platform: "feishu", status: "stored", kind: "pending_process", reason: "待处理" },
      { message_id: 2, platform: "feishu", status: "send_failed", kind: "retry", reason: "可重试" },
      { message_id: 3, platform: "dingtalk", status: "replied", kind: "receipt_follow_up", reason: "回执超时未确认" },
    ],
  };
  const entries = entriesFromStats(stats);
  assert.equal(entries.length, 1);
  assert.equal(entries[0].kind, "receipt_overdue");
  assert.equal(entries[0].key, "receipt_overdue:3");
  assert.equal(entries[0].body, "回执超时未确认");
  assert.deepEqual(entriesFromStats(null), []);
  assert.deepEqual(entriesFromStats({ suggestions: [] }), []);
});

test("entriesFromStats: 待办超期取服务端 todo_due，与回执超期同分类不同 key（PROD-13）", () => {
  const stats = {
    cursor: 40,
    suggestions: [
      { message_id: 7, platform: "feishu", status: "stored", kind: "todo_due", reason: "待办已过截止时间仍未处理" },
      { message_id: 7, platform: "feishu", status: "stored", kind: "pending_process", reason: "待处理" },
      { message_id: 9, platform: "dingtalk", status: "replied", kind: "receipt_follow_up", reason: "回执超时未确认" },
    ],
  };
  const entries = entriesFromStats(stats);
  assert.deepEqual(entries.map((item) => item.key), ["todo_due:7", "receipt_overdue:9"]);
  assert.deepEqual(entries.map((item) => item.kind), ["receipt_overdue", "receipt_overdue"]);
  assert.deepEqual(entries.map((item) => item.source), ["todo", "receipt"]);
  assert.equal(entries[0].title, "#7 待办已超期");
  assert.equal(entries[0].body, "待办已过截止时间仍未处理");
  assert.equal(entries[0].seq, 40);
});

test("syncStats 返回本次新增条目，重复统计不再触发桌面提醒（PROD-13）", () => {
  const center = createNotificationCenter({ storage: memoryStorage() });
  const stats = { cursor: 5, suggestions: [{ message_id: 7, platform: "feishu", status: "stored", kind: "todo_due", reason: "已超期" }] };
  const added = center.syncStats(stats);
  assert.deepEqual(added.map((item) => item.key), ["todo_due:7"]);
  assert.equal(center.getUnread(), 1);
  assert.deepEqual(center.syncStats(stats), []);
  assert.equal(center.getUnread(), 1);
});

test("mergeEntries: 同 key 幂等，新条目置顶且有条数上限", () => {
  const first = entryFromEvent(messageEvent("message.created", {}, 10));
  const second = entryFromEvent(messageEvent("message.created", {}, 11));
  let entries = mergeEntries([], [first, second]);
  assert.deepEqual(entries.map((item) => item.seq), [11, 10]);
  entries = mergeEntries(entries, [first, second]);
  assert.equal(entries.length, 2);
  const many = [];
  for (let index = 0; index < MAX_ENTRIES + 20; index += 1) {
    many.push(entryFromEvent(messageEvent("message.created", { message_id: index + 100 }, index + 100)));
  }
  assert.equal(mergeEntries([], many).length, MAX_ENTRIES);
});

test("unreadCount / markRead: 逐条已读递减且重复标记不重复扣减", () => {
  const a = entryFromEvent(messageEvent("message.created", { message_id: 1 }, 1));
  const b = entryFromEvent(messageEvent("message.send_failed", { message_id: 2 }, 2));
  const entries = mergeEntries([], [a, b]);
  assert.equal(unreadCount(entries, []), 2);
  const read = markRead([], a.key);
  assert.equal(unreadCount(entries, read), 1);
  assert.deepEqual(markRead(read, a.key), read);
  assert.equal(unreadCount(entries, markRead(read, b.key)), 0);
});

test("markAllRead: 一次清零且保留既有已读键", () => {
  const a = entryFromEvent(messageEvent("message.created", { message_id: 1 }, 1));
  const b = entryFromEvent(messageEvent("message.created", { message_id: 2 }, 2));
  const entries = mergeEntries([], [a, b]);
  const read = markAllRead(["old:1"], entries);
  assert.equal(unreadCount(entries, read), 0);
  assert.ok(read.includes("old:1"));
  assert.equal(read.length, 3);
});

test("markRead: 已读键有上限，超限丢最早的键", () => {
  let read = [];
  for (let index = 0; index < MAX_READ_KEYS + 5; index += 1) read = markRead(read, `k:${index}`);
  assert.equal(read.length, MAX_READ_KEYS);
  assert.equal(read[0], "k:5");
  assert.equal(read[read.length - 1], `k:${MAX_READ_KEYS + 4}`);
});

test("loadRead / saveRead: 已读状态持久化，脏数据与不可用存储都降级", () => {
  const storage = memoryStorage();
  assert.deepEqual(loadRead(storage), []);
  assert.equal(saveRead(["new_message:1:1"], storage), true);
  assert.deepEqual(JSON.parse(storage.dump()[READ_STORAGE_KEY]), ["new_message:1:1"]);
  assert.deepEqual(loadRead(storage), ["new_message:1:1"]);
  storage.setItem(READ_STORAGE_KEY, "{不是 JSON");
  assert.deepEqual(loadRead(storage), []);
  storage.setItem(READ_STORAGE_KEY, '{"a":1}');
  assert.deepEqual(loadRead(storage), []);
  assert.deepEqual(loadRead(null), []);
  assert.equal(saveRead(["x"], null), false);
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); } };
  assert.deepEqual(loadRead(broken), []);
  assert.equal(saveRead(["x"], broken), false);
});

test("controller: 刷新后重建条目仍保持已读，未读不重复提醒", () => {
  const storage = memoryStorage();
  const first = createNotificationCenter({ storage });
  first.onEvent(messageEvent("message.created", { message_id: 5 }, 50));
  assert.equal(first.getUnread(), 1);
  first.markRead("new_message:5:50");
  assert.equal(first.getUnread(), 0);
  const reopened = createNotificationCenter({ storage });
  reopened.onEvent(messageEvent("message.created", { message_id: 5 }, 50));
  assert.equal(reopened.getEntries().length, 1);
  assert.equal(reopened.getUnread(), 0);
  assert.equal(reopened.isRead("new_message:5:50"), true);
});

test("controller: 桌面通知关闭或无权限时站内仍然计数", () => {
  const center = createNotificationCenter({ storage: memoryStorage() });
  center.onEvent(messageEvent("message.created", { message_id: 1 }, 1));
  center.onEvent(messageEvent("message.send_failed", { message_id: 2, status: "send_failed" }, 2));
  center.onEvent(messageEvent("message.status_changed", { message_id: 3, status: "replied" }, 3));
  center.syncStats({ cursor: 4, suggestions: [{ message_id: 4, platform: "feishu", status: "replied", kind: "receipt_follow_up", reason: "回执超时未确认" }] });
  assert.equal(center.getUnread(), 4);
  assert.deepEqual(center.getEntries().map((item) => item.kind), ["receipt_overdue", "receipt_pending", "send_failed", "new_message"]);
  assert.equal(center.markAllRead(), 0);
});

test("controller: reset 清空条目与已读，避免跨账号串读", () => {
  const storage = memoryStorage();
  const center = createNotificationCenter({ storage });
  center.onEvent(messageEvent("message.created", { message_id: 9 }, 9));
  center.markAllRead();
  center.reset();
  assert.deepEqual(center.getEntries(), []);
  assert.deepEqual(center.getReadKeys(), []);
  assert.deepEqual(loadRead(storage), []);
});

test("excerpt: 折叠空白并按上限截断，空正文有兜底", () => {
  assert.equal(excerpt("  多行\n  文本  "), "多行 文本");
  assert.equal(excerpt("a".repeat(80)).length, 61);
  assert.equal(excerpt(null), "");
  assert.equal(entryFromEvent(messageEvent("message.created", { content_text: null })).body, "（无文本内容）");
});