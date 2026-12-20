// PROD-11 统一设置中心纯逻辑：Tab 定义、平台接入状态、账号白名单、只读判定与表单校验。
// 不发起网络请求、不接触凭据值：平台只呈现「已配置/未配置」，账号只呈现契约 UserPublic 字段。
import { NOTIFY_LABELS } from "../notify/desktop.js";

export const SETTINGS_TABS = [
  { key: "platforms", label: "平台接入" },
  { key: "ai", label: "AI 供应商" },
  { key: "notify", label: "通知偏好" },
  { key: "data", label: "会话与数据" },
  { key: "account", label: "账号" },
];

export const PLATFORM_CATALOG = [
  { id: "dingtalk", label: "钉钉" },
  { id: "feishu", label: "飞书" },
];

export const ROLE_LABELS = { admin: "管理员", agent: "值班员" };

// 契约 UserPublic / UserSession 的可见字段白名单：口令明文与摘要永不进入视图模型。
export const ACCOUNT_FIELDS = ["user_id", "username", "display_name", "role", "active", "created_at", "updated_at"];
export const SESSION_FIELDS = ["user_id", "username", "display_name", "role", "session_expires_at"];

// PROD-16：保留天数已开放在线配置（仅管理员）；清理只删超期归档消息，且必须显式确认后触发。
export const RETENTION_NOTICE = "保留天数可在线配置（仅管理员）；显式清理只删除超过保留期的归档消息（confirmed / dead），活跃消息与回执异常消息不受影响，每次操作都留审计。";
export const READONLY_NOTICE = "当前角色为值班员，设置中心只读；账号、模型切换、保留配置与清理需管理员权限。";

export const EXPORT_OPTIONS = [
  { kind: "messages", label: "消息 CSV", description: "全量消息的扁平字段与状态" },
  { kind: "todos", label: "待办 CSV", description: "待办聚合、截止时间、负责人与超期标记" },
  { kind: "stats", label: "统计 CSV", description: "KPI 与平台/状态维度的计数" },
];

export const MIN_RETENTION_DAYS = 1;
export const MAX_RETENTION_DAYS = 3650;

export function isSettingsTab(key) {
  return SETTINGS_TABS.some((tab) => tab.key === key);
}

export function isAdmin(role) {
  return role === "admin";
}

export function isReadOnly(role) {
  return !isAdmin(role);
}

export function roleLabel(role) {
  return ROLE_LABELS[role] || role || "未知角色";
}

// health.checks.adapters 是后端实际装配结果（逗号分隔，未装配任何 Adapter 时为 "none"）。
export function configuredPlatforms(health) {
  const raw = (health && health.checks && health.checks.adapters) || "";
  return String(raw).split(",").map((item) => item.trim()).filter((item) => item && item !== "none");
}

export function platformRows(health) {
  const configured = configuredPlatforms(health);
  const rows = PLATFORM_CATALOG.map((platform) => ({
    ...platform,
    configured: configured.includes(platform.id),
    state: configured.includes(platform.id) ? "已配置" : "未配置",
  }));
  // 目录外的 Adapter 也如实列出，不隐藏后端真实装配。
  for (const id of configured) {
    if (!PLATFORM_CATALOG.some((platform) => platform.id === id)) {
      rows.push({ id, label: id, configured: true, state: "已配置" });
    }
  }
  return rows;
}

function pick(source, fields) {
  const out = {};
  for (const key of fields) {
    if (source && source[key] !== undefined) out[key] = source[key];
  }
  return out;
}

export function publicAccount(user) {
  return pick(user, ACCOUNT_FIELDS);
}

export function accountRows(payload) {
  const items = (payload && payload.items) || [];
  return items.map(publicAccount);
}

export function sessionView(session) {
  return { ...pick(session, SESSION_FIELDS), roleLabel: roleLabel(session && session.role) };
}

export function notifyRows(prefs) {
  return Object.keys(NOTIFY_LABELS).map((kind) => ({
    kind,
    label: NOTIFY_LABELS[kind],
    enabled: Boolean(prefs && prefs[kind] === true),
  }));
}

export function retentionFacts(health) {
  const checks = (health && health.checks) || {};
  const value = (key) => (checks[key] === undefined || checks[key] === "" ? "未知" : String(checks[key]));
  return [
    { key: "database_backend", label: "存储后端", value: value("database_backend") },
    { key: "worker_heartbeat", label: "回执 Worker", value: value("worker_heartbeat") },
    { key: "outbox_pending", label: "待发送队列", value: value("outbox_pending") },
    { key: "send_failed", label: "发送失败待重试", value: value("send_failed") },
    { key: "dead", label: "已转人工", value: value("dead") },
  ];
}

// PROD-16：保留天数只接受 1–3650 的整数；与后端 src/runtime/retention.py parse_days 同口径。
export function validateRetentionDays(value) {
  const text = String(value === undefined || value === null ? "" : value).trim();
  if (!/^\d+$/.test(text)) return { ok: false, error: "保留天数必须是整数" };
  const days = Number(text);
  if (days < MIN_RETENTION_DAYS || days > MAX_RETENTION_DAYS) {
    return { ok: false, error: `保留天数必须在 ${MIN_RETENTION_DAYS}–${MAX_RETENTION_DAYS} 天之间` };
  }
  return { ok: true, value: days };
}

export function retentionView(config) {
  const source = config && config.source;
  return {
    days: (config && Number(config.retention_days)) || 90,
    sourceLabel: source === "config" ? "在线配置" : "部署默认值",
    cutoff: (config && config.cutoff) || "—",
    purgeable: Number((config && config.purgeable) || 0),
    archiveStatuses: (config && config.archive_statuses) || ["confirmed", "dead"],
    updatedAt: (config && config.updated_at) || null,
  };
}

export function cleanupNotice(result) {
  const deleted = Number((result && result.deleted) || 0);
  return deleted === 0
    ? "本次没有超期归档消息，未删除任何数据；操作已留审计。"
    : `已删除 ${deleted} 条超期归档消息（截止 ${(result && result.cutoff) || "—"}），活跃消息未受影响；操作已留审计。`;
}

export function validateNewAccount({ username = "", password = "", role = "agent", displayName = "" } = {}) {
  const errors = {};
  const name = String(username).trim();
  if (name.length < 1 || name.length > 32) errors.username = "账号长度需为 1–32 个字符";
  if (String(password).length < 8 || String(password).length > 128) errors.password = "口令长度需为 8–128 个字符";
  if (!Object.prototype.hasOwnProperty.call(ROLE_LABELS, role)) errors.role = "角色只能是管理员或值班员";
  if (String(displayName).length > 64) errors.displayName = "显示名不超过 64 个字符";
  return { ok: Object.keys(errors).length === 0, errors };
}

// PATCH 只允许契约的四个字段；空口令不提交，避免误改他人凭据。
export function accountPatch({ displayName, role, active, password } = {}) {
  const patch = {};
  if (displayName !== undefined && displayName !== "") patch.display_name = String(displayName);
  if (role !== undefined && role !== "") {
    if (!Object.prototype.hasOwnProperty.call(ROLE_LABELS, role)) throw new Error("角色只能是管理员或值班员");
    patch.role = role;
  }
  if (active !== undefined && active !== null) patch.active = Boolean(active);
  if (password) {
    if (String(password).length < 8 || String(password).length > 128) throw new Error("口令长度需为 8–128 个字符");
    patch.password = String(password);
  }
  if (Object.keys(patch).length === 0) throw new Error("至少修改一项");
  return patch;
}