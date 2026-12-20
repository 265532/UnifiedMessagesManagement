// PROD-18 站内通知中心纯逻辑。与桌面通知共用同一张 WS 事件映射表（EVENT_TO_REMINDER），
// 但不读桌面开关、不查通知权限：桌面通知关了或被拒权限时，站内铃铛仍然有提醒。
// 「超期」取服务端 stats.suggestions：receipt_follow_up（replied + 回执超时）与
// PROD-13 的 todo_due（待办已过 due_at 仍未处理），均不自造截止时间。
// 浏览器存储通过 storage 注入，便于 node --test 离线验证，不发起任何网络请求。
import { EVENT_TO_REMINDER } from "./desktop.js";

export const CENTER_KINDS = ["new_message", "send_failed", "receipt_overdue", "receipt_pending"];

export const CENTER_LABELS = {
  "new_message": "新消息",
  "send_failed": "失败",
  "receipt_overdue": "超期",
  "receipt_pending": "回执",
};

// 回执提醒只认这两个目标态；其余流转不刷通知，避免每次状态变化都产生噪音。
export const RECEIPT_STATUSES = ["replied", "confirmed"];
export const OVERDUE_SUGGESTION_KIND = "receipt_follow_up";
export const TODO_DUE_SUGGESTION_KIND = "todo_due";
export const MAX_ENTRIES = 100;
export const MAX_READ_KEYS = 400;
export const READ_STORAGE_KEY = "umm.notify.read";
const EXCERPT_LIMIT = 60;

export function excerpt(text, limit = EXCERPT_LIMIT) {
  const flat = String(text === null || text === undefined ? "" : text).replace(/\s+/g, " ").trim();
  if (!flat) return "";
  return flat.length > limit ? `${flat.slice(0, limit)}…` : flat;
}

function seqOf(event, message) {
  if (Number.isInteger(event.cursor)) return event.cursor;
  return Number.isInteger(message.version) ? message.version : 0;
}

export function entryFromEvent(event) {
  const kind = event && EVENT_TO_REMINDER[event.type];
  if (!kind) return null;
  const message = (event.data && event.data.message) || null;
  if (!message || !Number.isInteger(message.message_id)) return null;
  if (kind === "receipt_pending" && !RECEIPT_STATUSES.includes(message.status)) return null;
  const who = message.sender_name || "未知发送人";
  const titles = {
    "new_message": `${who} 发来新消息`,
    "send_failed": `#${message.message_id} 回复发送失败`,
    "receipt_pending": message.status === "confirmed"
      ? `#${message.message_id} 平台已确认回执`
      : `#${message.message_id} 已回复，等待平台回执`,
  };
  const seq = seqOf(event, message);
  return {
    key: `${kind}:${message.message_id}:${seq}`,
    kind,
    messageId: message.message_id,
    platform: message.platform || "",
    status: message.status || "",
    title: titles[kind],
    body: excerpt(message.content_text) || "（无文本内容）",
    at: message.occurred_at || "",
    seq,
  };
}

// 「超期」分类同时承载回执超期与待办超期，分类 id 沿用 PROD-18 冻结的 receipt_overdue；
// 两者用 source 与前缀不同的 key 区分，互不覆盖。
export function entriesFromStats(stats) {
  const items = (stats && stats.suggestions) || [];
  const seq = Number.isInteger(stats && stats.cursor) ? stats.cursor : 0;
  const entries = [];
  for (const item of items) {
    if (!item || !Number.isInteger(item.message_id)) continue;
    const base = {
      kind: "receipt_overdue",
      messageId: item.message_id,
      platform: item.platform || "",
      status: item.status || "",
      at: "",
      seq,
    };
    if (item.kind === OVERDUE_SUGGESTION_KIND) {
      entries.push({
        ...base,
        key: `receipt_overdue:${item.message_id}`,
        source: "receipt",
        title: `#${item.message_id} 回执超期未确认`,
        body: item.reason || "回执超时未确认，建议跟进平台送达状态",
      });
    } else if (item.kind === TODO_DUE_SUGGESTION_KIND) {
      entries.push({
        ...base,
        key: `todo_due:${item.message_id}`,
        source: "todo",
        title: `#${item.message_id} 待办已超期`,
        body: item.reason || "待办已过截止时间仍未处理，建议尽快跟进",
      });
    }
  }
  return entries;
}

// 同 key 即同一条通知：WS 重放与重复统计只保留首次位置，不重排、不重复计未读。
export function mergeEntries(existing, incoming) {
  const seen = new Set();
  const kept = [];
  for (const item of existing || []) {
    if (!item || !item.key || seen.has(item.key)) continue;
    seen.add(item.key);
    kept.push(item);
  }
  const fresh = [];
  for (const item of incoming || []) {
    if (!item || !item.key || seen.has(item.key)) continue;
    seen.add(item.key);
    fresh.push(item);
  }
  return [...fresh.reverse(), ...kept].slice(0, MAX_ENTRIES);
}

export function unreadCount(entries, readKeys) {
  const read = new Set(readKeys || []);
  return (entries || []).filter((item) => item && !read.has(item.key)).length;
}

function cleanKeys(readKeys) {
  return (readKeys || []).filter((item) => typeof item === "string" && item);
}

export function markRead(readKeys, key) {
  const list = cleanKeys(readKeys);
  if (!key || list.includes(key)) return list;
  return [...list, key].slice(-MAX_READ_KEYS);
}

export function markAllRead(readKeys, entries) {
  const list = cleanKeys(readKeys);
  const seen = new Set(list);
  for (const item of entries || []) {
    if (!item || !item.key || seen.has(item.key)) continue;
    seen.add(item.key);
    list.push(item.key);
  }
  return list.slice(-MAX_READ_KEYS);
}

export function loadRead(storage) {
  const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
  if (!store) return [];
  try {
    const saved = JSON.parse(store.getItem(READ_STORAGE_KEY) || "[]");
    return Array.isArray(saved) ? cleanKeys(saved).slice(-MAX_READ_KEYS) : [];
  } catch (error) {
    return [];
  }
}

export function saveRead(readKeys, storage) {
  const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
  if (!store) return false;
  try {
    store.setItem(READ_STORAGE_KEY, JSON.stringify(cleanKeys(readKeys).slice(-MAX_READ_KEYS)));
    return true;
  } catch (error) {
    return false;
  }
}

// 条目本身只存活在本次会话（断线补拉会按游标重建）；已读集合落 localStorage，刷新后不重复提醒。
export function createNotificationCenter({ storage } = {}) {
  let entries = [];
  let readKeys = loadRead(storage);
  function unread() { return unreadCount(entries, readKeys); }
  function persist() { saveRead(readKeys, storage); }
  return {
    onEvent(event) {
      const entry = entryFromEvent(event);
      if (!entry) return null;
      entries = mergeEntries(entries, [entry]);
      return entry;
    },
    syncStats(stats) {
      const incoming = entriesFromStats(stats);
      const known = new Set(entries.map((item) => item.key));
      entries = mergeEntries(entries, incoming);
      return incoming.filter((item) => !known.has(item.key));
    },
    getEntries() { return entries.slice(); },
    getReadKeys() { return readKeys.slice(); },
    getUnread: unread,
    isRead(key) { return readKeys.includes(key); },
    markRead(key) { readKeys = markRead(readKeys, key); persist(); return unread(); },
    markAllRead() { readKeys = markAllRead(readKeys, entries); persist(); return unread(); },
    reset() { entries = []; readKeys = []; persist(); },
  };
}