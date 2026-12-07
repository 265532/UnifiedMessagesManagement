"""WebSocket 事件总线：把入口/发送线程的状态变化推给统一入口页面。

事件格式对齐 ``docs/design/websocket-events.md``：
``{"type": ..., "cursor": <message_status_history.id>, "data": {"message": {...}}}``
游标取状态历史自增 id，断线后前端按游标补拉。
"""

from __future__ import annotations

import asyncio
import logging
import threading

logger = logging.getLogger("runtime.hub")


class EventHub:
    def __init__(self) -> None:
        self._clients: set = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def attach(self, websocket) -> None:
        with self._lock:
            self._clients.add(websocket)

    def detach(self, websocket) -> None:
        with self._lock:
            self._clients.discard(websocket)

    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def broadcast(self, event: dict) -> None:
        """线程安全：从任意线程把事件投递到 FastAPI 的事件循环。"""
        loop = self._loop
        if loop is None or not loop.is_running():
            return
        with self._lock:
            clients = list(self._clients)
        for client in clients:
            try:
                asyncio.run_coroutine_threadsafe(self._safe_send(client, event), loop)
            except RuntimeError:  # 事件循环已关闭
                logger.debug("事件循环不可用，跳过推送")
                return

    async def _safe_send(self, client, event: dict) -> None:
        try:
            await client.send_json(event)
        except Exception:  # noqa: BLE001 - 断线客户端直接摘除
            self.detach(client)
