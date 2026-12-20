// PROD-03 离线单测：node --test web/src/notify/desktop.test.js
// 不发起网络调用、不连真实平台；浏览器能力全部注入，覆盖触发/开关/降级/角标。
import test from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_NOTIFY_PREFS,
  EVENT_TO_REMINDER,
  NOTIFY_LABELS,
  permissionOf,
  requestNotificationPermission,
  notifyFromEvent,
  updateBadge,
  createNotifyController,
  loadPrefs,
  savePrefs,
} from "./desktop.js";

function grantedEnv() {
  const shown = [];
  return {
    shown,
    env: {
      notification: { permission: "granted", show: (title, options) => { shown.push({ title, options }); return { title, options }; } },
      document: { title: "统一消息管理" },
    },
  };
}

test("notifyFromEvent: message.created 触发新消息提醒", () => {
  const { shown, env } = grantedEnv();
  const result = notifyFromEvent({ type: "message.created", message_id: "m-1" }, DEFAULT_NOTIFY_PREFS, env);
  assert.equal(result.kind, "new_message");
  assert.equal(result.notified, true);
  assert.equal(result.degraded, false);
  assert.equal(shown.length, 1);
  assert.match(shown[0].title, /新消息/);
});

test("notifyFromEvent: message.send_failed 触发失败提醒", () => {
  const { env } = grantedEnv();
  const result = notifyFromEvent({ type: "message.send_failed" }, DEFAULT_NOTIFY_PREFS, env);
  assert.equal(result.kind, "send_failed");
  assert.equal(result.notified, true);
});

test("notifyFromEvent: message.status_changed 触发待回执提醒", () => {
  const { env } = grantedEnv();
  const result = notifyFromEvent({ type: "message.status_changed" }, DEFAULT_NOTIFY_PREFS, env);
  assert.equal(result.kind, "receipt_pending");
  assert.equal(result.notified, true);
});

test("prefs: 关闭某一类后不通知且不影响其他类", () => {
  const { shown, env } = grantedEnv();
  const prefs = { ...DEFAULT_NOTIFY_PREFS, "new_message": false };
  assert.deepEqual(notifyFromEvent({ type: "message.created" }, prefs, env).reason, "disabled");
  assert.equal(shown.length, 0);
  assert.equal(notifyFromEvent({ type: "message.send_failed" }, prefs, env).notified, true);
});

test("denied: 权限拒绝优雅降级，不调用通知构造器", () => {
  const { shown, env } = grantedEnv();
  env.notification.permission = "denied";
  const result = notifyFromEvent({ type: "message.created" }, DEFAULT_NOTIFY_PREFS, env);
  assert.equal(result.degraded, true);
  assert.equal(result.notified, false);
  assert.equal(result.reason, "permission_denied");
  assert.equal(shown.length, 0);
});

test("default: 未在事件回调中主动申请权限，走降级", async () => {
  const { env } = grantedEnv();
  env.notification.permission = "default";
  let asked = 0;
  env.notification.requestPermission = async () => { asked += 1; return "granted"; };
  const result = notifyFromEvent({ type: "message.created" }, DEFAULT_NOTIFY_PREFS, env);
  assert.equal(result.reason, "permission_default");
  assert.equal(asked, 0);
  assert.equal(await requestNotificationPermission(env), "granted");
  assert.equal(asked, 1);
});

test("permissionOf: 缺少浏览器 Notification API 时按 denied 处理", () => {
  assert.equal(permissionOf({}), "denied");
  assert.equal(permissionOf({ notification: { permission: "granted" } }), "granted");
});

test("badge: updateBadge 累加与清零", () => {
  const doc = { title: "" };
  assert.equal(updateBadge(3, { document: doc }), "(3) 统一消息管理");
  assert.equal(doc.title, "(3) 统一消息管理");
  assert.equal(updateBadge(0, { document: doc }), "统一消息管理");
  assert.equal(doc.title, "统一消息管理");
  assert.equal(updateBadge(-5, { document: doc }), "统一消息管理");
});

test("badge: 权限降级时角标仍生效，markRead 清零", () => {
  const { env } = grantedEnv();
  env.notification.permission = "denied";
  const controller = createNotifyController({ env });
  const first = controller.onEvent({ type: "message.created" });
  assert.equal(first.degraded, true);
  assert.equal(first.unread, 1);
  assert.equal(env.document.title, "(1) 统一消息管理");
  assert.equal(controller.onEvent({ type: "message.send_failed" }).unread, 1);
  assert.equal(controller.markRead(), "统一消息管理");
  assert.equal(controller.getUnread(), 0);
});

test("prefs: setPref 只接受已知类型且强制布尔", () => {
  const controller = createNotifyController({});
  assert.equal(controller.setPref("new_message", 0)["new_message"], false);
  assert.equal(controller.setPref("unknown", true).unknown, undefined);
});

test("prefs: localStorage 读写与非法值回退", () => {
  const data = new Map();
  const storage = { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v) };
  assert.deepEqual(loadPrefs(storage), DEFAULT_NOTIFY_PREFS);
  assert.equal(savePrefs({ ...DEFAULT_NOTIFY_PREFS, "send_failed": false }, storage), true);
  assert.equal(loadPrefs(storage)["send_failed"], false);
  data.set("umm.notify.prefs", "{broken");
  assert.deepEqual(loadPrefs(storage), DEFAULT_NOTIFY_PREFS);
  assert.equal(savePrefs(DEFAULT_NOTIFY_PREFS, null), false);
});

test("未知事件与契约事件映射一致", () => {
  assert.equal(notifyFromEvent({ type: "connection.ready" }).reason, "unmapped_event");
  assert.equal(notifyFromEvent(null).reason, "unmapped_event");
  assert.equal(EVENT_TO_REMINDER["message.reply_accepted"], undefined);
  // PROD-03 的三类提醒行为不变；PROD-13 增加待办超期第四类，仍为精确 pin。
  assert.equal(Object.keys(NOTIFY_LABELS).length, 4);
  assert.deepEqual(Object.keys(NOTIFY_LABELS), ["new_message", "send_failed", "receipt_pending", "todo_due"]);
});

test("待办超期提醒可配置且权限拒绝时降级（PROD-13）", () => {
  const shown = [];
  const env = { notification: { permission: "granted", show: (title, options) => shown.push({ title, options }) } };
  const event = { type: "todo.due", message_id: "#7" };
  const granted = notifyFromEvent(event, DEFAULT_NOTIFY_PREFS, env);
  assert.equal(granted.kind, "todo_due");
  assert.equal(granted.notified, true);
  assert.equal(shown[0].title, "统一消息管理 · 待办超期");
  assert.equal(shown[0].options.body, "#7");
  const off = { ...DEFAULT_NOTIFY_PREFS, todo_due: false };
  assert.equal(notifyFromEvent(event, off, env).reason, "disabled");
  const denied = notifyFromEvent(event, DEFAULT_NOTIFY_PREFS, { notification: { permission: "denied" } });
  assert.equal(denied.degraded, true);
  assert.equal(denied.notified, false);
});
