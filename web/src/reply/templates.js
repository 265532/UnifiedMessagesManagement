// PROD-12 回复模板前端纯逻辑：占位符渲染 + 启用模板排序（与服务端 templates.py 同口径）。
// 回复框下拉只展示 active 模板，按 position,id 升序；点击/选中后把占位符替换为当前消息字段。

export const TEMPLATE_PLACEHOLDERS = ["{sender}", "{message_id}", "{messageId}"];

// 只替换已知占位符；未知占位符原样保留。
// {messageId} 是提案里的别名，与任务 DoD 的 {message_id} 等价。
// 单次扫描替换：替换进来的发送人名里若含 {message_id} 字样，不会被二次展开。
export function renderTemplate(body, message = {}) {
  const sender = message && message.sender_name != null ? String(message.sender_name) : "";
  const messageId = message && message.message_id != null ? String(message.message_id) : "";
  return String(body == null ? "" : body).replace(
    /\{(sender|message_id|messageId)\}/g,
    (match, key) => (key === "sender" ? sender : messageId),
  );
}

export function activeTemplates(items = []) {
  const rows = Array.isArray(items) ? items : [];
  return rows
    .filter((item) => item && item.active)
    .slice()
    .sort((a, b) => {
      const positionDiff = (Number(a.position) || 0) - (Number(b.position) || 0);
      return positionDiff !== 0 ? positionDiff : (Number(a.id) || 0) - (Number(b.id) || 0);
    });
}
