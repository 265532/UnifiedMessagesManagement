// PROD-05 历史归档视图纯逻辑：活跃 / 归档互斥 + 复用既有三类筛选 + 时间闭区间。
// 时间字段取冻结契约的 occurred_at；不做时区换算，不发起网络请求。

export const ARCHIVE_STATUSES = ["confirmed", "dead"];
export const DEFAULT_VIEW = "active";

export function isArchived(message) {
  return Boolean(message) && ARCHIVE_STATUSES.includes(message.status);
}

function dayOf(message) {
  const raw = message && message.occurred_at;
  if (typeof raw !== "string" || raw.length < 10) return "";
  return raw.slice(0, 10);
}

// from/to 为 YYYY-MM-DD，两端闭区间；缺 occurred_at 时不进入有时间边界的结果。
export function inTimeRange(message, from = "", to = "") {
  const day = dayOf(message);
  if (!from && !to) return true;
  if (!day) return false;
  if (from && day < from) return false;
  if (to && day > to) return false;
  return true;
}

export function filterMessages(messages, options = {}) {
  const {
    keyword = "",
    status = "all",
    platform = "all",
    view = DEFAULT_VIEW,
    from = "",
    to = "",
  } = options;
  const archiveView = view === "archive"; // 非法 view 值保守回退为活跃视图
  const rows = Array.isArray(messages) ? messages : [];
  return rows.filter((item) => {
    if (!item) return false;
    if (archiveView ? !isArchived(item) : isArchived(item)) return false;
    if (status !== "all" && item.status !== status) return false;
    if (platform !== "all" && item.platform !== platform) return false;
    if (keyword && !(item.content_text || "").includes(keyword)) return false;
    if (!inTimeRange(item, from, to)) return false;
    return true;
  });
}
