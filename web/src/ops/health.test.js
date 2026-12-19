// PROD-17 运维面板前端纯逻辑单测（node --test，离线、无网络、无浏览器）。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  CHECK_LABELS,
  RECENT_FAILURE_LIMIT,
  backlog,
  checkRows,
  failureCount,
  heartbeatLabel,
  opsStatus,
  recentFailures,
  wsClients,
} from "./health.js";

const HEALTHY = {
  status: "ok",
  checks: {
    database: "ok", database_backend: "mysql", adapters: "dingtalk,feishu",
    websocket_clients: "3", worker_heartbeat: "ok",
    outbox_pending: "0", send_failed: "0", dead: "0",
  },
};
const DEGRADED = {
  status: "degraded",
  checks: {
    database: "error", database_backend: "sqlite", adapters: "none",
    websocket_clients: "0", worker_heartbeat: "absent",
    outbox_pending: "12", send_failed: "4", dead: "2",
  },
};

const level = (rows, key) => rows.find((row) => row.key === key).level;
const value = (rows, key) => rows.find((row) => row.key === key).value;

test("八项检查覆盖 DoD 要求的探测面", () => {
  const rows = checkRows(HEALTHY);
  assert.deepEqual(rows.map((row) => row.key), Object.keys(CHECK_LABELS));
  assert.equal(rows.length, 8);
  for (const key of ["database", "database_backend", "worker_heartbeat", "outbox_pending", "websocket_clients"]) {
    assert.ok(rows.some((row) => row.key === key));
  }
});

test("健康库全部检查为 ok 或 info", () => {
  const rows = checkRows(HEALTHY);
  assert.equal(rows.every((row) => ["ok", "info"].includes(row.level)), true);
  assert.equal(value(rows, "database"), "正常");
  assert.equal(value(rows, "database_backend"), "mysql");
});

test("数据库不可用时如实标红且服务端结论为降级", () => {
  const rows = checkRows(DEGRADED);
  assert.equal(level(rows, "database"), "error");
  assert.equal(value(rows, "database"), "不可用");
  assert.deepEqual(opsStatus(DEGRADED), { status: "degraded", label: "降级运行" });
  assert.deepEqual(opsStatus(HEALTHY), { status: "ok", label: "运行正常" });
});

test("Worker 心跳三态如实呈现，absent 不谎称正常", () => {
  assert.equal(heartbeatLabel("ok"), "正常");
  assert.equal(heartbeatLabel("stale"), "心跳过期");
  assert.equal(heartbeatLabel("absent"), "未部署 Worker");
  assert.equal(heartbeatLabel(""), "未知");
  assert.equal(level(checkRows(DEGRADED), "worker_heartbeat"), "warn");
  assert.equal(value(checkRows({ checks: { worker_heartbeat: "stale" } }), "worker_heartbeat"), "心跳过期");
});

test("outbox 积压与失败计数分级：积压 warn、失败/转人工 error", () => {
  const rows = checkRows(DEGRADED);
  assert.equal(level(rows, "outbox_pending"), "warn");
  assert.equal(level(rows, "send_failed"), "error");
  assert.equal(level(rows, "dead"), "error");
  assert.deepEqual(backlog(DEGRADED), { pending: 12, sendFailed: 4, dead: 2 });
});

test("WS 连接数如实读取，0 不冒充异常", () => {
  assert.equal(wsClients(HEALTHY), 3);
  assert.equal(wsClients(DEGRADED), 0);
  assert.equal(level(checkRows(DEGRADED), "websocket_clients"), "info");
});

test("未装配任何平台时给出 warn 而非 ok", () => {
  assert.equal(level(checkRows(DEGRADED), "adapters"), "warn");
  assert.equal(level(checkRows(HEALTHY), "adapters"), "ok");
  assert.equal(value(checkRows(HEALTHY), "adapters"), "dingtalk,feishu");
});

test("健康检查缺失或为空时全部降级为未知，不抛异常", () => {
  for (const input of [null, undefined, {}, { checks: {} }]) {
    const rows = checkRows(input);
    assert.equal(rows.length, 8);
    assert.equal(value(rows, "database"), "未知");
    assert.equal(value(rows, "database_backend"), "未知");
    assert.equal(value(rows, "worker_heartbeat"), "未知");
  }
  assert.deepEqual(opsStatus(null), { status: "unknown", label: "状态未知" });
  assert.deepEqual(backlog(null), { pending: 0, sendFailed: 0, dead: 0 });
  assert.equal(wsClients(null), 0);
});

test("非法计数按 0 处理，不产生 NaN 或负数", () => {
  const rows = checkRows({ checks: { outbox_pending: "abc", send_failed: "-3", dead: "1.9", websocket_clients: "x" } });
  assert.equal(value(rows, "outbox_pending"), "0");
  assert.equal(value(rows, "send_failed"), "0");
  assert.equal(value(rows, "dead"), "1");
  assert.equal(wsClients({ checks: { websocket_clients: "x" } }), 0);
});

const STATS = {
  failure_count: 3,
  suggestions: [
    { message_id: 1, platform: "feishu", status: "stored", kind: "pending_process", reason: "待处理" },
    { message_id: 5, platform: "dingtalk", status: "send_failed", kind: "retry", reason: "可重试" },
    { message_id: 9, platform: "feishu", status: "dead", kind: "manual", reason: "需人工" },
    { message_id: 7, platform: "dingtalk", status: "replied", kind: "receipt_follow_up", kindExtra: "", reason: "回执超时" },
  ],
};

test("最近失败只取失败与跟进类，排除待处理建议", () => {
  const rows = recentFailures(STATS);
  assert.deepEqual(rows.map((row) => row.kind), ["manual", "receipt_follow_up", "retry"]);
  assert.equal(rows.some((row) => row.kind === "pending_process"), false);
});

test("最近失败按 message_id 倒序（越大越新）", () => {
  assert.deepEqual(recentFailures(STATS).map((row) => row.messageId), [9, 7, 5]);
});

test("最近失败带中文类型标签与可追踪 message_id", () => {
  const rows = recentFailures(STATS);
  assert.deepEqual(rows.map((row) => row.kindLabel), ["需人工", "回执待跟进", "可重试"]);
  assert.equal(rows[0].platform, "feishu");
  assert.equal(rows[0].reason, "需人工");
});

test("最近失败条数受限且 limit 可配置", () => {
  const many = { suggestions: Array.from({ length: 30 }, (_, i) => ({ message_id: i + 1, platform: "feishu", status: "dead", kind: "manual", reason: "需人工" })) };
  assert.equal(recentFailures(many).length, RECENT_FAILURE_LIMIT);
  assert.equal(recentFailures(many, 3).length, 3);
  assert.equal(recentFailures(many, 0).length, 0);
  assert.equal(recentFailures(many, -2).length, 0);
});

test("统计缺失时最近失败为空、失败数为 0", () => {
  assert.deepEqual(recentFailures(null), []);
  assert.deepEqual(recentFailures({}), []);
  assert.equal(failureCount(null), 0);
  assert.equal(failureCount({ failure_count: "x" }), 0);
  assert.equal(failureCount(STATS), 3);
});

test("不修改入参（只读面板不改共享状态）", () => {
  const snapshot = JSON.stringify(STATS);
  recentFailures(STATS);
  checkRows(HEALTHY);
  assert.equal(JSON.stringify(STATS), snapshot);
});