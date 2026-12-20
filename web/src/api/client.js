import { API_BASE } from "../config.js";

// 所有路径必须与 contracts/openapi.json 的 paths 一致，禁止新增契约外路由。
// 认证复用会话 Cookie；401 统一交给 onUnauthorized 拦截，未认证不再访问消息接口。
export const API_ROUTES = {
  login: "/api/v1/auth/login",
  logout: "/api/v1/auth/logout",
  me: "/api/v1/auth/me",
  messages: "/api/v1/messages",
  message: "/api/v1/messages/{messageId}",
  process: "/api/v1/messages/{messageId}/process",
  reply: "/api/v1/messages/{messageId}/reply",
  retry: "/api/v1/messages/{messageId}/retry",
  confirm: "/api/v1/messages/{messageId}/confirm",
  batch: "/api/v1/messages/batch",
  todos: "/api/v1/todos",
  todo: "/api/v1/todos/{messageId}",
  stats: "/api/v1/stats",
  aiProviders: "/api/v1/ai/providers",
  aiActive: "/api/v1/ai/active",
  aiSummary: "/api/v1/messages/{messageId}/summary",
  aiMetrics: "/api/v1/ai/metrics",
  aiAdvice: "/api/v1/messages/{messageId}/advice",
  adviceAdopt: "/api/v1/advice/{adviceId}/adopt",
  adviceMetrics: "/api/v1/ai/advice-metrics",
  briefings: "/api/v1/briefings",
  briefing: "/api/v1/briefings/{briefingId}",
  briefingExport: "/api/v1/briefings/{briefingId}/export",
  briefingHandover: "/api/v1/briefings/{briefingId}/handover",
  rules: "/api/v1/rules",
  rule: "/api/v1/rules/{ruleId}",
  rulePreview: "/api/v1/rules/{ruleId}/preview",
  ruleRun: "/api/v1/rules/{ruleId}/run",
  ruleMarks: "/api/v1/rules/marks",
  audit: "/api/v1/audit",
  ask: "/api/v1/ask",
  events: "/api/v1/events",
  eventScan: "/api/v1/events/scan",
  eventMerge: "/api/v1/events/merge",
  eventUndo: "/api/v1/events/undo",
  eventSplit: "/api/v1/events/{eventId}/split",
  eventProcess: "/api/v1/events/{eventId}/process",
  health: "/api/v1/health",
  replyTemplates: "/api/v1/reply-templates",
  replyTemplate: "/api/v1/reply-templates/{templateId}",
  replyTemplatesOrder: "/api/v1/reply-templates/order",
  users: "/api/v1/users",
  user: "/api/v1/users/{user_id}",
  attachments: "/api/v1/messages/{messageId}/attachments",
  attachmentDownload: "/api/v1/messages/{messageId}/attachments/{attachmentIndex}/download",
  exportCatalog: "/api/v1/export",
  exportCsv: "/api/v1/export/{kind}",
  retention: "/api/v1/retention",
  retentionCleanup: "/api/v1/retention/cleanup",
};

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function expand(route, messageId, templateId, userId, attachmentIndex, exportKind, adviceId, briefingId, ruleId, eventId) {
  let expanded = route;
  if (messageId !== undefined) expanded = expanded.replace("{messageId}", encodeURIComponent(messageId));
  if (adviceId !== undefined) expanded = expanded.replace("{adviceId}", encodeURIComponent(adviceId));
  if (briefingId !== undefined) expanded = expanded.replace("{briefingId}", encodeURIComponent(briefingId));
  if (ruleId !== undefined) expanded = expanded.replace("{ruleId}", encodeURIComponent(ruleId));
  if (eventId !== undefined) expanded = expanded.replace("{eventId}", encodeURIComponent(eventId));
  if (templateId !== undefined) expanded = expanded.replace("{templateId}", encodeURIComponent(templateId));
  if (userId !== undefined) expanded = expanded.replace("{user_id}", encodeURIComponent(userId));
  if (attachmentIndex !== undefined) {
    expanded = expanded.replace("{attachmentIndex}", encodeURIComponent(attachmentIndex));
  }
  if (exportKind !== undefined) {
    expanded = expanded.replace("{kind}", encodeURIComponent(exportKind));
  }
  return expanded;
}

export function createClient({ fetchImpl = fetch, onUnauthorized = () => {} } = {}) {
  async function request(route, { method = "GET", body, messageId, templateId, userId, attachmentIndex, adviceId, briefingId, ruleId, eventId, query = "", text = false } = {}) {
    const url = expand(route, messageId, templateId, userId, attachmentIndex, undefined, adviceId, briefingId, ruleId, eventId) + query;
    if (!url.startsWith(API_BASE)) {
      throw new ApiError("契约外路由", 400);
    }
    const response = await fetchImpl(url, {
      method,
      credentials: "include",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (response.status === 401) {
      onUnauthorized();
      throw new ApiError("unauthorized", 401);
    }
    if (!response.ok) {
      // 服务端校验失败的具体原因（如「assignee 必须是已启用的账号用户名」）要能显示到表单上。
      let detail = "";
      try {
        detail = (await response.json()).message || "";
      } catch {
        detail = "";
      }
      throw new ApiError(detail || `请求失败 ${response.status}`, response.status);
    }
    return response.status === 204 ? null : (text ? response.text() : response.json());
  }

  return {
    login: (username, password) =>
      request(API_ROUTES.login, { method: "POST", body: { username, password } }),
    logout: () => request(API_ROUTES.logout, { method: "POST" }),
    me: () => request(API_ROUTES.me),
    listMessages: (query = "") => request(API_ROUTES.messages, { query }),
    // PROD-08（ADR-0007）：服务端搜索与分页。q 覆盖正文/发送人/会话，日期为闭区间，
    // offset 作用于过滤后的结果集，响应 total 是命中总数（不受 limit/offset 影响）。
    searchMessages: ({
      q = "", platform = "", status = "", dateFrom = "", dateTo = "",
      limit, offset = 0, cursor,
    } = {}) => {
      const params = new URLSearchParams();
      if (q) params.set("q", q);
      if (platform) params.set("platform", platform);
      if (status) params.set("status", status);
      if (dateFrom) params.set("date_from", dateFrom);
      if (dateTo) params.set("date_to", dateTo);
      if (limit !== undefined) params.set("limit", String(limit));
      if (offset) params.set("offset", String(offset));
      if (cursor !== undefined) params.set("cursor", String(cursor));
      const query = params.toString();
      return request(API_ROUTES.messages, { query: query ? `?${query}` : "" });
    },
    getMessage: (messageId) => request(API_ROUTES.message, { messageId }),
    process: (messageId, version) =>
      request(API_ROUTES.process, { method: "POST", messageId, body: { version } }),
    reply: (messageId, { text, clientRequestId, messageType = "text" } = {}) =>
      request(API_ROUTES.reply, {
        method: "POST", messageId,
        body: { text, client_request_id: clientRequestId, message_type: messageType },
      }),
    retry: (messageId, reason = "用户手动重试") =>
      request(API_ROUTES.retry, { method: "POST", messageId, body: { reason } }),
    // CL-01（ADR-0003）：回执确认。receipt.client_request_id 省略时由服务端取最近一次 outbox。
    confirm: (messageId, receipt) =>
      request(API_ROUTES.confirm, { method: "POST", messageId, body: { receipt } }),
    // PROD-14（ADR-0007）：批量已处理 / 重试 / 忽略，按条幂等并逐条回显。
    // action="status" 是同一端点上的只读批量查询，用来同步服务端忽略标记。
    batchMessages: ({ action, messageIds, note } = {}) =>
      request(API_ROUTES.batch, {
        method: "POST",
        body: note ? { action, message_ids: messageIds, note } : { action, message_ids: messageIds },
      }),
    listTodos: (query = "") => request(API_ROUTES.todos, { query }),
    updateTodo: (messageId, patch = {}) =>
      request(API_ROUTES.todo, { method: "PATCH", messageId, body: patch }),
    stats: () => request(API_ROUTES.stats),
    // PROD-06（ADR-0004）：AI 供应商注册表、运行时切换、按 message_id 摘要、AI 指标。
    listAiProviders: () => request(API_ROUTES.aiProviders),
    setActiveModel: ({ provider, model, scene = "summary" }) =>
      request(API_ROUTES.aiActive, { method: "PUT", body: { provider, model, scene } }),
    summarize: (messageId) => request(API_ROUTES.aiSummary, { method: "POST", messageId }),
    aiMetrics: () => request(API_ROUTES.aiMetrics),
    // PROD-20（ADR-0008）：AI 值班参谋。生成只读建议卡、记录人工采纳、读取采纳率；
    // 不自动发送/确认/改状态——「采纳草稿」只把文本填进回复框，发送仍走 reply()。
    adviseMessage: (messageId) => request(API_ROUTES.aiAdvice, { method: "POST", messageId }),
    adoptAdvice: (adviceId, kind) =>
      request(API_ROUTES.adviceAdopt, { method: "POST", adviceId, body: { kind } }),
    adviceMetrics: () => request(API_ROUTES.adviceMetrics),
    // PROD-21（ADR-0009）：交班简报 / 值班日报。生成/列表/详情/导出/人工交班确认；
    // 只统计、不改消息状态；导出走 text 模式（Markdown / CSV），不按 JSON 解析。
    listBriefings: (limit = 20) => request(API_ROUTES.briefings, { query: `?limit=${encodeURIComponent(limit)}` }),
    createBriefing: ({ windowStart, windowEnd, label } = {}) => {
      const body = {};
      if (windowStart) body.window_start = windowStart;
      if (windowEnd) body.window_end = windowEnd;
      if (label) body.label = label;
      return request(API_ROUTES.briefings, { method: "POST", body });
    },
    getBriefing: (briefingId) => request(API_ROUTES.briefing, { briefingId }),
    briefingExport: (briefingId, format = "markdown") =>
      request(API_ROUTES.briefingExport, {
        briefingId,
        query: `?format=${encodeURIComponent(format)}`,
        text: true,
      }),
    handoverBriefing: (briefingId, note = "") =>
      request(API_ROUTES.briefingHandover, { method: "POST", briefingId, body: note ? { note } : {} }),
    // PROD-23（ADR-0011）：规则自动化中心。无代码规则（条件→内部动作）；预览只读、执行只写内部标记与审计。
    listRules: () => request(API_ROUTES.rules),
    createRule: (payload) => request(API_ROUTES.rules, { method: "POST", body: payload }),
    updateRule: (ruleId, patch = {}) => request(API_ROUTES.rule, { method: "PATCH", ruleId, body: patch }),
    previewRule: (ruleId) => request(API_ROUTES.rulePreview, { method: "POST", ruleId }),
    runRule: (ruleId) => request(API_ROUTES.ruleRun, { method: "POST", ruleId }),
    listRuleMarks: () => request(API_ROUTES.ruleMarks),
    listAudit: (action = "") =>
      request(API_ROUTES.audit, { query: `${action ? `?action=${encodeURIComponent(action)}&` : "?"}limit=10` }),
    // PROD-24（ADR-0012）：问消息——自然语言 → 结构化筛选 → 只读摘要回答；每条结论带 message_id 回链。
    ask: (question) => request(API_ROUTES.ask, { method: "POST", body: { question } }),
    // PROD-25（ADR-0013）：跨平台同事件合并——自动扫描/手动合并/拆分/联动处理/撤销。
    listEvents: () => request(API_ROUTES.events),
    scanEvents: (windowHours = 24) => request(API_ROUTES.eventScan, { method: "POST", body: { window_hours: windowHours } }),
    mergeEvents: (messageIds, title = "") =>
      request(API_ROUTES.eventMerge, { method: "POST", body: title ? { message_ids: messageIds, title } : { message_ids: messageIds } }),
    splitEvent: (eventId, messageIds) =>
      request(API_ROUTES.eventSplit, { method: "POST", eventId, body: { message_ids: messageIds } }),
    processEvent: (eventId) => request(API_ROUTES.eventProcess, { method: "POST", eventId }),
    undoEvent: () => request(API_ROUTES.eventUndo, { method: "POST", body: {} }),
    health: () => request(API_ROUTES.health),
    // PROD-12（ADR-0007）：回复模板库。列表任意登录用户可读（回复框下拉），
    // 新增/编辑（含停用、position 排序）/批量排序仅 admin。
    listTemplates: () => request(API_ROUTES.replyTemplates),
    createTemplate: ({ title, body, position, active } = {}) =>
      request(API_ROUTES.replyTemplates, { method: "POST", body: { title, body, position, active } }),
    updateTemplate: (templateId, patch = {}) =>
      request(API_ROUTES.replyTemplate, { method: "PATCH", templateId, body: patch }),
    reorderTemplates: (ids) =>
      request(API_ROUTES.replyTemplatesOrder, { method: "PUT", body: { ids } }),
    // PROD-11（复用 PROD-09 既有路由）：账号 Tab。三条均仅 admin，值班员调用返回 403；
    // 响应只含契约 UserPublic 字段，口令明文与摘要永不下发。
    listUsers: () => request(API_ROUTES.users),
    createUser: ({ username, password, role = "agent", displayName } = {}) =>
      request(API_ROUTES.users, {
        method: "POST",
        body: { username, password, role, display_name: displayName },
      }),
    updateUser: (userId, patch = {}) =>
      request(API_ROUTES.user, { method: "PATCH", userId, body: patch }),
    // PROD-15（ADR-0007）：入站附件。清单任意登录用户可读；GET 下载地址在未落地时会先
    // 经平台通道下载、白名单/大小/SHA-256 校验并内容寻址落地，再返回字节。
    listAttachments: (messageId) => request(API_ROUTES.attachments, { messageId }),
    downloadAttachment: (messageId, attachmentIndex) =>
      request(API_ROUTES.attachmentDownload, { method: "POST", messageId, attachmentIndex }),
    attachmentDownloadUrl: (messageId, attachmentIndex) =>
      expand(API_ROUTES.attachmentDownload, messageId, undefined, undefined, attachmentIndex),
    // PROD-16（ADR-0007）：导出清单/CSV 与数据保留配置。CSV 直接走浏览器下载（同域 Cookie
    // 自动携带），不经 request() 的 JSON 解析；配置变更与清理仅 admin，服务端返回 403。
    listExports: () => request(API_ROUTES.exportCatalog),
    exportUrl: (kind) =>
      expand(API_ROUTES.exportCsv, undefined, undefined, undefined, undefined, kind),
    retention: () => request(API_ROUTES.retention),
    updateRetention: (days) =>
      request(API_ROUTES.retention, { method: "PUT", body: { retention_days: days } }),
    cleanupRetention: () => request(API_ROUTES.retentionCleanup, { method: "POST" }),
  };
}
