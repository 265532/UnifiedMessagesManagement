import { WS_URL, RECONNECT_BASE_MS, POLL_INTERVAL_MS } from "../config.js";

// 连接 /ws/v1（认证复用会话 Cookie，服务端校验 Origin）。事件格式与 5 种事件类型
// 见 docs/design/websocket-events.md；断线后按 cursor 补拉并按游标去重。
export const EVENT_TYPES = [
  "message.created",
  "message.status_changed",
  "message.reply_accepted",
  "message.send_failed",
  "connection.ready",
];

export function dedupeByCursor(events, lastCursor) {
  const seen = new Set();
  return events.filter((event) => {
    if (!Number.isInteger(event.cursor) || event.cursor <= lastCursor) return false;
    if (seen.has(event.cursor)) return false;
    seen.add(event.cursor);
    return true;
  });
}

export function createStream({
  WebSocketImpl = WebSocket,
  fetchMessages,
  onEvent = () => {},
  onStatus = () => {},
  onCursor = () => {},
} = {}) {
  let socket = null;
  let cursor = 0;
  let attempts = 0;
  let pollTimer = null;
  let stopped = false;

  function emit(event) {
    if (!event || !EVENT_TYPES.includes(event.type)) return;
    if (Number.isInteger(event.cursor)) {
      if (event.cursor <= cursor) return;
      cursor = event.cursor;
      onCursor(cursor);
    }
    onEvent(event);
  }

  async function backfill() {
    const page = await fetchMessages(`?cursor=${cursor}`);
    const items = (page && page.items) || [];
    const events = items.map((item) => ({
      cursor: item.cursor,
      type: "message.created",
      data: item,
    }));
    dedupeByCursor(events, cursor).forEach(emit);
  }

  function startPolling() {
    if (pollTimer) return;
    onStatus("polling");
    pollTimer = setInterval(() => {
      backfill().catch(() => onStatus("offline"));
    }, POLL_INTERVAL_MS);
  }

  function reconnect() {
    if (stopped) return;
    attempts += 1;
    const delay = Math.min(RECONNECT_BASE_MS * 2 ** Math.min(attempts, 5), 30000);
    onStatus("reconnecting");
    setTimeout(connect, delay);
  }

  function connect() {
    if (stopped) return;
    try {
      socket = new WebSocketImpl(WS_URL);
    } catch (error) {
      startPolling();
      reconnect();
      return;
    }
    socket.onopen = () => {
      attempts = 0;
      onStatus("online");
      backfill().catch(() => {});
    };
    socket.onmessage = (message) => {
      try { emit(JSON.parse(message.data)); } catch (error) { /* 忽略非法帧 */ }
    };
    socket.onclose = () => {
      onStatus("offline");
      startPolling();
      reconnect();
    };
    socket.onerror = () => onStatus("offline");
  }

  return {
    start() { stopped = false; connect(); },
    stop() {
      stopped = true;
      if (pollTimer) clearInterval(pollTimer);
      pollTimer = null;
      if (socket) socket.close();
    },
    getCursor() { return cursor; },
  };
}
