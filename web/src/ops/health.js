// PROD-17 只读运维面板纯逻辑：健康探测、Worker 心跳、outbox 积压、WS 连接数与最近失败。
// 事实源只有 /api/v1/health 的 checks 与 /api/v1/stats 的聚合，不发起写请求、不新增路由。

export const CHECK_LABELS = {
  database: "数据库探测",
  database_backend: "存储后端",
  adapters: "已装配平台",
  websocket_clients: "WebSocket 连接",
  worker_heartbeat: "Worker 心跳",
  outbox_pending: "待发送队列",
  send_failed: "发送失败",
  dead: "已转人工",
};

// absent 如实报告「未部署 Worker」，不谎称 ok。
export const HEARTBEAT_LABELS = { ok: "正常", stale: "心跳过期", absent: "未部署 Worker" };
export const FAILURE_KIND_LABELS = { retry: "可重试", manual: "需人工", receipt_follow_up: "回执待跟进" };
export const RECENT_FAILURE_LIMIT = 8;

function raw(health, key) {
  const checks = (health && health.checks) || {};
  return checks[key] === undefined || checks[key] === null ? "" : String(checks[key]);
}

function count(health, key) {
  const value = Number(raw(health, key));
  return Number.isFinite(value) && value >= 0 ? Math.floor(value) : 0;
}

export function heartbeatLabel(status) {
  return HEARTBEAT_LABELS[status] || "未知";
}

export function opsStatus(health) {
  const status = (health && health.status) || "unknown";
  return { status, label: status === "ok" ? "运行正常" : status === "degraded" ? "降级运行" : "状态未知" };
}

export function wsClients(health) {
  return count(health, "websocket_clients");
}

export function backlog(health) {
  return {
    pending: count(health, "outbox_pending"),
    sendFailed: count(health, "send_failed"),
    dead: count(health, "dead"),
  };
}

// level 只表达展示分级，不替代服务端 status 结论。
export function checkRows(health) {
  const database = raw(health, "database");
  const heartbeat = raw(health, "worker_heartbeat");
  const adapters = raw(health, "adapters");
  const pending = count(health, "outbox_pending");
  const sendFailed = count(health, "send_failed");
  const dead = count(health, "dead");
  const counter = (value, badLevel) => (value === 0 ? "ok" : badLevel);
  return [
    { key: "database", label: CHECK_LABELS.database, value: database === "ok" ? "正常" : database === "error" ? "不可用" : "未知", level: database === "ok" ? "ok" : database === "error" ? "error" : "warn" },
    { key: "database_backend", label: CHECK_LABELS.database_backend, value: raw(health, "database_backend") || "未知", level: "info" },
    { key: "adapters", label: CHECK_LABELS.adapters, value: adapters || "未知", level: adapters && adapters !== "none" ? "ok" : "warn" },
    { key: "websocket_clients", label: CHECK_LABELS.websocket_clients, value: String(wsClients(health)), level: "info" },
    { key: "worker_heartbeat", label: CHECK_LABELS.worker_heartbeat, value: heartbeatLabel(heartbeat), level: heartbeat === "ok" ? "ok" : "warn" },
    { key: "outbox_pending", label: CHECK_LABELS.outbox_pending, value: String(pending), level: counter(pending, "warn") },
    { key: "send_failed", label: CHECK_LABELS.send_failed, value: String(sendFailed), level: counter(sendFailed, "error") },
    { key: "dead", label: CHECK_LABELS.dead, value: String(dead), level: counter(dead, "error") },
  ];
}

// 最近失败取 stats.suggestions 里的失败/跟进类，按 message_id 倒序（越大越新）截断。
export function recentFailures(stats, limit = RECENT_FAILURE_LIMIT) {
  const items = (stats && stats.suggestions) || [];
  return items
    .filter((item) => Object.prototype.hasOwnProperty.call(FAILURE_KIND_LABELS, item.kind))
    .slice()
    .sort((a, b) => b.message_id - a.message_id)
    .slice(0, Math.max(0, limit))
    .map((item) => ({
      messageId: item.message_id,
      platform: item.platform,
      status: item.status,
      kind: item.kind,
      kindLabel: FAILURE_KIND_LABELS[item.kind],
      reason: item.reason,
    }));
}

export function failureCount(stats) {
  const value = Number(stats && stats.failure_count);
  return Number.isFinite(value) && value >= 0 ? Math.floor(value) : 0;
}