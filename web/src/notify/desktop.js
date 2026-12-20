// PROD-03 桌面通知纯逻辑模块。
// 事件类型与 docs/design/websocket-events.md 的 5 种契约事件一致；
// 浏览器对象通过 env 注入，便于 node --test 离线验证，不发起任何网络请求。

export const DEFAULT_NOTIFY_PREFS = {
  "new_message": true,
  "send_failed": true,
  "receipt_pending": true,
  "todo_due": true,
};

export const EVENT_TO_REMINDER = {
  "message.created": "new_message",
  "message.send_failed": "send_failed",
  "message.status_changed": "receipt_pending",
  // PROD-13：到期待办由服务端 stats.suggestions 的 todo_due 适配而来，不是 WS 契约事件。
  "todo.due": "todo_due",
  // message.reply_accepted / connection.ready 不产生提醒
};

export const NOTIFY_LABELS = {
  "new_message": "新消息",
  "send_failed": "失败",
  "receipt_pending": "待回执",
  "todo_due": "待办超期",
};

const PREFS_KEY = "umm.notify.prefs";
const BASE_TITLE = "统一消息管理";

export function permissionOf(env = {}) {
  if (env.notification) return env.notification.permission || "denied";
  if (typeof Notification !== "undefined") return Notification.permission;
  return "denied";
}

// 仅在用户手势中调用：浏览器不允许在 WS 事件回调里弹权限申请。
export async function requestNotificationPermission(env = {}) {
  const injected = env.notification;
  if (injected && typeof injected.requestPermission === "function") {
    return injected.requestPermission();
  }
  if (typeof Notification !== "undefined" && typeof Notification.requestPermission === "function") {
    return Notification.requestPermission();
  }
  return "denied";
}

function showNotification(title, options, env = {}) {
  const injected = env.notification;
  if (injected && typeof injected.show === "function") return injected.show(title, options);
  if (typeof Notification !== "undefined") return new Notification(title, options);
  return null;
}

// 权限不可用时的降级通道：标题角标始终可用（页面仍在运行时）。
export function updateBadge(unread, env = {}) {
  const injectedDoc = env.document || null;
  const count = Math.max(0, Number(unread) || 0);
  const base = env.baseTitle || BASE_TITLE;
  const title = count > 0 ? `(${count}) ${base}` : base;
  if (typeof document !== "undefined") document.title = title;
  else if (injectedDoc) injectedDoc.title = title;
  return title;
}

export function notifyFromEvent(event, prefs = DEFAULT_NOTIFY_PREFS, env = {}) {
  const kind = event && EVENT_TO_REMINDER[event.type];
  if (!kind) return { kind: null, notified: false, degraded: false, reason: "unmapped_event" };
  if (!prefs || prefs[kind] !== true) {
    return { kind, notified: false, degraded: false, reason: "disabled" };
  }
  const permission = permissionOf(env);
  if (permission !== "granted") {
    // "default" 不主动弹权限；"denied" 直接降级。两者都不调用通知构造器。
    return {
      kind,
      notified: false,
      degraded: true,
      reason: permission === "default" ? "permission_default" : "permission_denied",
    };
  }
  const shown = showNotification(`统一消息管理 · ${NOTIFY_LABELS[kind]}`, {
    body: typeof event.message_id === "string" ? event.message_id : "",
    tag: `umm-${kind}`,
  }, env);
  if (!shown) return { kind, notified: false, degraded: true, reason: "notification_unavailable" };
  return { kind, notified: true, degraded: false, reason: "granted" };
}

export function createNotifyController(options = {}) {
  const prefs = { ...DEFAULT_NOTIFY_PREFS, ...(options.prefs || {}) };
  const env = options.env || {};
  let unread = 0;
  return {
    prefs,
    onEvent(event) {
      const result = notifyFromEvent(event, prefs, env);
      if (result.kind === "new_message" && result.reason !== "disabled" && result.reason !== "unmapped_event") {
        unread += 1; // 权限降级时角标仍是有效提示
      }
      updateBadge(unread, env);
      return { ...result, unread };
    },
    markRead() { unread = 0; return updateBadge(0, env); },
    setPref(kind, enabled) {
      if (Object.prototype.hasOwnProperty.call(prefs, kind)) prefs[kind] = Boolean(enabled);
      return { ...prefs };
    },
    getUnread() { return unread; },
  };
}

export function loadPrefs(storage) {
  const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
  const prefs = { ...DEFAULT_NOTIFY_PREFS };
  if (!store) return prefs;
  try {
    const saved = JSON.parse(store.getItem(PREFS_KEY) || "{}");
    for (const kind of Object.keys(DEFAULT_NOTIFY_PREFS)) {
      if (typeof saved[kind] === "boolean") prefs[kind] = saved[kind];
    }
  } catch (error) {
    // 本地存储不可用时回退默认配置，不影响主闭环
  }
  return prefs;
}

export function savePrefs(prefs, storage) {
  const store = storage || (typeof localStorage !== "undefined" ? localStorage : null);
  if (!store) return false;
  try {
    const payload = {};
    for (const kind of Object.keys(DEFAULT_NOTIFY_PREFS)) payload[kind] = prefs[kind] === true;
    store.setItem(PREFS_KEY, JSON.stringify(payload));
    return true;
  } catch (error) {
    return false;
  }
}
