// 前端状态：加载 / 空态 / 失败 / 重试 / 断线重连 / 未认证都必须可见。
// replying 只表示「回复已受理」，发送结果与回执以服务端推送为准，不乐观假报成功。
export const STATUS_LABELS = {
  received: "已接收",
  stored: "已入库",
  displayed: "已展示",
  processed: "已处理",
  replying: "回复中",
  replied: "已发送（待回执）",
  confirmed: "已确认",
  parse_failed: "解析失败",
  ignored: "已忽略",
  send_failed: "发送失败",
  dead: "已转人工",
};

export const CONNECTION_LABELS = {
  online: "实时连接正常",
  reconnecting: "正在重连",
  polling: "实时通道不可用，降级轮询",
  offline: "连接断开，等待补拉",
};

export function createInitialState() {
  return {
    authenticated: false,
    unauthorized: false,
    loading: false,
    error: null,
    messages: [],
    todos: [],
    selectedId: null,
    statusFilter: "all",
    platformFilter: "all",
    connection: "offline",
    cursor: 0,
    activeView: "inbox",
  };
}

export function reduce(state, action) {
  switch (action.type) {
    case "auth.ok":
      return { ...state, authenticated: true, unauthorized: false, error: null };
    case "auth.unauthorized":
      return { ...state, authenticated: false, unauthorized: true, messages: [], todos: [] };
    case "load.start":
      return { ...state, loading: true, error: null };
    case "load.error":
      return { ...state, loading: false, error: action.error };
    case "messages.set":
      return { ...state, loading: false, messages: action.messages };
    case "message.upsert": {
      const rest = state.messages.filter((item) => item.message_id !== action.message.message_id);
      return { ...state, messages: [action.message, ...rest] };
    }
    case "todos.set":
      return { ...state, todos: action.todos };
    case "select":
      return { ...state, selectedId: action.messageId, activeView: "reply" };
    case "connection":
      return { ...state, connection: action.connection };
    case "cursor":
      return { ...state, cursor: action.cursor };
    case "view":
      return { ...state, activeView: action.view };
    case "filter":
      return { ...state, statusFilter: action.statusFilter, platformFilter: action.platformFilter };
    default:
      return state;
  }
}
