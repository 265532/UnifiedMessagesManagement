// PROD-11 设置中心前端纯逻辑单测（node --test，离线、无网络、无浏览器）。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  ACCOUNT_FIELDS,
  EXPORT_OPTIONS,
  RETENTION_NOTICE,
  SETTINGS_TABS,
  accountPatch,
  accountRows,
  cleanupNotice,
  configuredPlatforms,
  isReadOnly,
  isSettingsTab,
  notifyRows,
  platformRows,
  publicAccount,
  retentionFacts,
  retentionView,
  roleLabel,
  sessionView,
  validateNewAccount,
  validateRetentionDays,
} from "./center.js";

const HEALTH_BOTH = { status: "ok", checks: { adapters: "dingtalk,feishu", database_backend: "mysql", outbox_pending: "3", send_failed: "1", dead: "0", worker_heartbeat: "ok" } };
const HEALTH_NONE = { status: "degraded", checks: { adapters: "none" } };

test("五个 Tab 与 DoD 清单一致且顺序稳定", () => {
  assert.deepEqual(SETTINGS_TABS.map((tab) => tab.key), ["platforms", "ai", "notify", "data", "account"]);
  assert.deepEqual(SETTINGS_TABS.map((tab) => tab.label), ["平台接入", "AI 供应商", "通知偏好", "会话与数据", "账号"]);
});

test("isSettingsTab 只接受已定义 Tab", () => {
  assert.equal(isSettingsTab("account"), true);
  assert.equal(isSettingsTab("secrets"), false);
  assert.equal(isSettingsTab(""), false);
});

test("平台接入状态只有已配置/未配置两种取值", () => {
  const rows = platformRows(HEALTH_BOTH);
  assert.deepEqual(rows.map((row) => row.state), ["已配置", "已配置"]);
  assert.deepEqual(platformRows(HEALTH_NONE).map((row) => row.state), ["未配置", "未配置"]);
  for (const row of [...rows, ...platformRows(HEALTH_NONE)]) {
    assert.ok(["已配置", "未配置"].includes(row.state));
  }
});

test("单个平台装配时另一个如实显示未配置", () => {
  const rows = platformRows({ checks: { adapters: "feishu" } });
  assert.equal(rows.find((row) => row.id === "dingtalk").state, "未配置");
  assert.equal(rows.find((row) => row.id === "feishu").state, "已配置");
});

test("健康检查缺失或为空时全部未配置，不抛异常", () => {
  assert.deepEqual(configuredPlatforms(null), []);
  assert.deepEqual(configuredPlatforms({}), []);
  assert.deepEqual(configuredPlatforms({ checks: {} }), []);
  assert.equal(platformRows(undefined).every((row) => row.state === "未配置"), true);
});

test("目录外 Adapter 也如实列出为已配置", () => {
  const rows = platformRows({ checks: { adapters: "feishu,wecom" } });
  assert.equal(rows.length, 3);
  assert.deepEqual(rows[2], { id: "wecom", label: "wecom", configured: true, state: "已配置" });
});

test("平台行不携带任何凭据字段", () => {
  const rows = platformRows({ checks: { adapters: "dingtalk", credential_blob: "should-not-leak", token_blob: "should-not-leak" } });
  for (const row of rows) {
    assert.deepEqual(Object.keys(row).sort(), ["configured", "id", "label", "state"]);
  }
});

test("admin 可写、agent 只读、未知角色按只读处理", () => {
  assert.equal(isReadOnly("admin"), false);
  assert.equal(isReadOnly("agent"), true);
  assert.equal(isReadOnly(undefined), true);
  assert.equal(isReadOnly("root"), true);
});

test("roleLabel 覆盖两种契约角色并兜底未知值", () => {
  assert.equal(roleLabel("admin"), "管理员");
  assert.equal(roleLabel("agent"), "值班员");
  assert.equal(roleLabel(""), "未知角色");
});

test("publicAccount 白名单丢弃口令明文与摘要等敏感字段", () => {
  const view = publicAccount({
    user_id: 2, username: "duty", display_name: "值班员", role: "agent", active: true,
    created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-02T00:00:00Z",
    password: "leaked-plain", password_hash: "leaked-hash", token: "leaked-token", api_secret: "leaked",
  });
  assert.deepEqual(Object.keys(view).sort(), [...ACCOUNT_FIELDS].sort());
  assert.equal(JSON.stringify(view).includes("leaked"), false);
});

test("publicAccount 对空输入返回空对象", () => {
  assert.deepEqual(publicAccount(null), {});
  assert.deepEqual(publicAccount({}), {});
});

test("accountRows 逐条脱敏并保留 total 之外的 items 顺序", () => {
  const rows = accountRows({ items: [{ user_id: 1, username: "a", password_hash: "x" }, { user_id: 2, username: "b", password: "y" }], total: 2 });
  assert.deepEqual(rows.map((row) => row.user_id), [1, 2]);
  assert.equal(JSON.stringify(rows).includes("password"), false);
  assert.deepEqual(accountRows(null), []);
});

test("sessionView 只暴露会话可见字段，不回显会话凭据", () => {
  const view = sessionView({
    user_id: 1, username: "admin", display_name: "管理员", role: "admin",
    session_expires_at: "2026-12-20T00:00:00Z", session_token: "leaked-session", cookie: "leaked-cookie",
  });
  assert.equal(view.roleLabel, "管理员");
  assert.equal(view.session_token, undefined);
  assert.equal(view.cookie, undefined);
  assert.equal(JSON.stringify(view).includes("leaked"), false);
});

test("notifyRows 与四类提醒标签一一对应（PROD-13 增加待办超期）", () => {
  const rows = notifyRows({ new_message: true, send_failed: false, receipt_pending: true, todo_due: true });
  assert.deepEqual(rows.map((row) => row.kind), ["new_message", "send_failed", "receipt_pending", "todo_due"]);
  assert.deepEqual(rows.map((row) => row.enabled), [true, false, true, true]);
  assert.deepEqual(notifyRows(null).map((row) => row.enabled), [false, false, false, false]);
});

test("retentionFacts 只读展示后端事实，缺失项标注未知", () => {
  const facts = retentionFacts(HEALTH_BOTH);
  assert.equal(facts.find((fact) => fact.key === "database_backend").value, "mysql");
  assert.equal(facts.find((fact) => fact.key === "outbox_pending").value, "3");
  assert.equal(retentionFacts(null).every((fact) => fact.value === "未知"), true);
  // PROD-16 起保留配置已开放在线修改，旧「只读/尚未开放」声明撤销。
  assert.match(RETENTION_NOTICE, /仅管理员/);
  assert.match(RETENTION_NOTICE, /归档消息/);
  assert.doesNotMatch(RETENTION_NOTICE, /尚未开放在线修改/);
});

test("validateNewAccount 按契约长度与角色枚举校验", () => {
  assert.equal(validateNewAccount({ username: "duty2", password: "long-enough-pass", role: "agent" }).ok, true);
  assert.equal(validateNewAccount({ username: "", password: "long-enough-pass" }).errors.username !== undefined, true);
  assert.equal(validateNewAccount({ username: "duty2", password: "short" }).errors.password !== undefined, true);
  assert.equal(validateNewAccount({ username: "duty2", password: "long-enough-pass", role: "root" }).errors.role !== undefined, true);
  assert.equal(validateNewAccount({ username: "x".repeat(33), password: "long-enough-pass" }).errors.username !== undefined, true);
  assert.equal(validateNewAccount({ username: "duty2", password: "long-enough-pass", displayName: "名".repeat(65) }).errors.displayName !== undefined, true);
});

test("accountPatch 只提交契约允许字段且空口令不提交", () => {
  assert.deepEqual(accountPatch({ displayName: "新名", role: "agent", active: false, password: "" }),
    { display_name: "新名", role: "agent", active: false });
  assert.deepEqual(accountPatch({ password: "brand-new-pass" }), { password: "brand-new-pass" });
});

test("accountPatch 拒绝空补丁、非法角色与弱口令", () => {
  assert.throws(() => accountPatch({}), /至少修改一项/);
  assert.throws(() => accountPatch({ role: "root" }), /角色/);
  assert.throws(() => accountPatch({ password: "short" }), /口令长度/);
});

// --- PROD-16：导出清单、保留天数配置与清理结果文案 ---
test("EXPORT_OPTIONS 覆盖三类 CSV 且不含内部备注导出", () => {
  assert.deepEqual(EXPORT_OPTIONS.map((item) => item.kind), ["messages", "todos", "stats"]);
  assert.ok(EXPORT_OPTIONS.every((item) => item.label.includes("CSV") && item.description));
});

test("validateRetentionDays 与后端同口径，只接受 1–3650 整数", () => {
  assert.deepEqual(validateRetentionDays("30"), { ok: true, value: 30 });
  assert.deepEqual(validateRetentionDays(1), { ok: true, value: 1 });
  for (const bad of [0, -1, 3651, "1e3", "abc", "", null, 1.5, undefined]) {
    assert.equal(validateRetentionDays(bad).ok, false, `应拒绝 ${String(bad)}`);
  }
});

test("retentionView 区分默认与在线配置并兜底缺失字段", () => {
  const view = retentionView({ retention_days: 30, source: "config", cutoff: "2026-11-20",
    purgeable: 4, archive_statuses: ["confirmed", "dead"] });
  assert.equal(view.days, 30);
  assert.equal(view.sourceLabel, "在线配置");
  assert.equal(view.cutoff, "2026-11-20");
  assert.equal(view.purgeable, 4);
  const fallback = retentionView(null);
  assert.equal(fallback.days, 90);
  assert.equal(fallback.sourceLabel, "部署默认值");
  assert.deepEqual(fallback.archiveStatuses, ["confirmed", "dead"]);
});

test("cleanupNotice 如实区分删除 0 条与删除若干条", () => {
  assert.match(cleanupNotice({ deleted: 0 }), /未删除任何数据/);
  assert.match(cleanupNotice({ deleted: 3, cutoff: "2026-11-20" }), /已删除 3 条/);
  assert.match(cleanupNotice({ deleted: 3, cutoff: "2026-11-20" }), /留审计/);
});