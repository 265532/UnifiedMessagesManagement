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
  todos: "/api/v1/todos",
  stats: "/api/v1/stats",
  health: "/api/v1/health",
};

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function expand(route, messageId) {
  return messageId === undefined
    ? route
    : route.replace("{messageId}", encodeURIComponent(messageId));
}

export function createClient({ fetchImpl = fetch, onUnauthorized = () => {} } = {}) {
  async function request(route, { method = "GET", body, messageId, query = "" } = {}) {
    const url = expand(route, messageId) + query;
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
      throw new ApiError(`请求失败 ${response.status}`, response.status);
    }
    return response.status === 204 ? null : response.json();
  }

  return {
    login: (username, password) =>
      request(API_ROUTES.login, { method: "POST", body: { username, password } }),
    logout: () => request(API_ROUTES.logout, { method: "POST" }),
    me: () => request(API_ROUTES.me),
    listMessages: (query = "") => request(API_ROUTES.messages, { query }),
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
    listTodos: (query = "") => request(API_ROUTES.todos, { query }),
    stats: () => request(API_ROUTES.stats),
    health: () => request(API_ROUTES.health),
  };
}
