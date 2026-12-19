// PROD-14 批量选择与结果回显的纯逻辑：不发起请求、不改入参，供 MessageWorkbench 与离线单测共用。
// 忽略是服务端视图标记（message_ignores），不是状态流转；这里只维护「哪些 id 被忽略」的集合。

export const BATCH_LABELS = { process: "批量已处理", retry: "批量重试", ignore: "批量忽略" };
export const UNIGNORE_LABEL = "取消忽略";
export const ACTION_LABELS = { ...BATCH_LABELS, unignore: UNIGNORE_LABEL };
export const MAX_BATCH_SIZE = 100;
export const OK_RESULTS = ["processed", "retrying", "ignored", "unignored", "already", "ok"];
export const RESULT_LABELS = {
  processed: "已处理",
  retrying: "已受理重试",
  ignored: "已忽略",
  unignored: "已取消忽略",
  already: "无需变更",
  ok: "已读取",
  rejected: "被拒绝",
  not_found: "消息不存在",
};

// 与 src/runtime/batch.py 的入口态判定保持一致：只有这些状态才会真正发生变更。
const CHANGEABLE = { process: ["stored", "displayed"], retry: ["send_failed"] };

export function toggleId(selected, id) {
  const next = new Set(selected);
  if (next.has(id)) next.delete(id);
  else next.add(id);
  return next;
}

export function toggleAll(selected, ids) {
  const next = new Set(selected);
  const all = ids.length > 0 && ids.every((id) => next.has(id));
  for (const id of ids) {
    if (all) next.delete(id);
    else next.add(id);
  }
  return next;
}

export function keepVisible(selected, ids) {
  const visible = new Set(ids);
  return new Set([...selected].filter((id) => visible.has(id)));
}

export function chunk(ids, size = MAX_BATCH_SIZE) {
  const width = Math.max(1, Math.floor(size) || 1);
  const parts = [];
  for (let index = 0; index < ids.length; index += width) parts.push(ids.slice(index, index + width));
  return parts;
}

export function actionableIds(selected, messages, action, ignoredIds = new Set()) {
  const rows = new Map((messages || []).map((item) => [item.message_id, item]));
  return [...selected].filter((id) => {
    const row = rows.get(id);
    if (!row) return false;
    if (action === "ignore") return !ignoredIds.has(id);
    if (action === "unignore") return ignoredIds.has(id);
    return (CHANGEABLE[action] || []).includes(row.status);
  });
}

export function summarize(result) {
  const rows = (result && result.results) || [];
  return {
    total: rows.length,
    succeeded: rows.filter((item) => OK_RESULTS.includes(item.result)).length,
    failed: rows.filter((item) => !OK_RESULTS.includes(item.result)).length,
    lines: rows.map((item) => ({
      messageId: item.message_id,
      label: RESULT_LABELS[item.result] || item.result,
      ok: OK_RESULTS.includes(item.result),
      reason: item.reason || "",
    })),
  };
}

export function mergeIgnored(ignoredIds, results) {
  const next = new Set(ignoredIds);
  for (const item of results || []) {
    if (typeof item.ignored !== "boolean") continue;
    if (item.ignored) next.add(item.message_id);
    else next.delete(item.message_id);
  }
  return next;
}

export function partitionIgnored(rows, ignoredIds, showIgnored) {
  return (rows || []).filter((item) => ignoredIds.has(item.message_id) === Boolean(showIgnored));
}