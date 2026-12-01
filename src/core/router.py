"""消息路由：按 (platform, message_type) 分发到已注册处理器。

未注册的路线必须显式拒绝，不允许静默丢弃；核心不内置任何平台分支。
"""

from __future__ import annotations

from typing import Any, Callable

Handler = Callable[[dict], Any]


class UnknownRoute(LookupError):
    """没有为该平台与消息类型注册处理器。"""


class MessageRouter:
    def __init__(self) -> None:
        self._handlers: dict[tuple[str, str], Handler] = {}

    def register(self, platform: str, message_type: str, handler: Handler) -> None:
        self._handlers[(platform, message_type)] = handler

    def route(self, message: dict) -> Any:
        key = (message.get("platform"), message.get("message_type"))
        handler = self._handlers.get(key)
        if handler is None:
            raise UnknownRoute(f"未注册路由: {key[0]}/{key[1]}")
        return handler(message)

    def registered_routes(self) -> list[tuple[str, str]]:
        return sorted(self._handlers)
