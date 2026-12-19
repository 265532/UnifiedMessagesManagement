// 统一时间显示（P0 文案净化）：列表 / 会话 / 时间线用相对时间，完整 ISO 收进 title 与元数据详情。
// 纯函数、无浏览器依赖，可离线单测；非法输入原样截断返回，不抛错。
export function formatTime(raw) {
  if (!raw) return "";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return String(raw).slice(0, 16);
  const now = new Date();
  const hm = date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (date.toDateString() === now.toDateString()) return "今天 " + hm;
  const yesterday = new Date(now.getTime() - 86400000);
  if (date.toDateString() === yesterday.toDateString()) return "昨天 " + hm;
  const md = date.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
  return md + " " + hm;
}

export function fullTime(raw) {
  return raw ? String(raw) : "";
}