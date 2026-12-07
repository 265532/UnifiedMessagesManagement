"""飞书长连接入口：只加载 SDK 的 ws 协议层，事件分发由本项目实现。

为什么不用官方 ``EventDispatcherHandler``：
``lark_oapi/__init__.py`` 会 ``from .api import *``，本机该包有约 1.6 万个模块
文件，Windows 首次导入需数十分钟，长连接就无法用于实时联调。长连接真正需要的
只是握手、心跳与帧解析（``lark_oapi/ws/client.py``），事件分发读取的是同一份
JSON payload，因此这里构造一个最小 ``_do_without_validation`` 处理器，并在导入
ws 层前给 ``lark_oapi`` 与本处理器模块做轻量占位。

边界：不改变协议、不绕过验签（长连接走 App 凭证与平台下发的会话，P2P 事件由
平台侧鉴权）；只是跳过与本任务无关的全量 API 类型生成代码。若 SDK 目录结构
变化导致占位失败，会显式报错并提示回退官方导入。
"""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import sys
import threading
import types

logger = logging.getLogger("runtime.feishu_ws")

MENTION_PATTERN = re.compile(r"@_user_\d+")


def _clean_content(content):
    """群聊 @机器人 时正文含 @_user_N 占位符；去掉便于阅读与匹配。"""
    if not isinstance(content, str):
        return content
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return content
    if isinstance(parsed, dict) and isinstance(parsed.get("text"), str):
        parsed["text"] = MENTION_PATTERN.sub("", parsed["text"]).strip()
        return json.dumps(parsed, ensure_ascii=False)
    return content


def _install_lightweight_lark():
    """把 lark_oapi 包与事件分发器替换为轻量占位，避免全量 API 导入。"""
    existing = sys.modules.get("lark_oapi")
    if getattr(existing, "_unified_lightweight", False):
        return
    spec = importlib.util.find_spec("lark_oapi")
    if spec is None or not spec.submodule_search_locations:
        raise ImportError("未安装 lark-oapi；无法建立飞书长连接")
    package = types.ModuleType("lark_oapi")
    package.__path__ = list(spec.submodule_search_locations)
    package.__package__ = "lark_oapi"
    package._unified_lightweight = True
    sys.modules["lark_oapi"] = package

    stub = types.ModuleType("lark_oapi.event.dispatcher_handler")

    class EventDispatcherHandler:  # noqa: D401 - 仅用于 ws 层的类型标注
        """最小占位：ws 层只调用 _do_without_validation。"""

    stub.EventDispatcherHandler = EventDispatcherHandler
    sys.modules["lark_oapi.event.dispatcher_handler"] = stub


class MinimalEventHandler:
    """只处理 im.message.receive_v1 的事件分发器。"""

    def __init__(self, on_message):
        self._on_message = on_message

    def _do_without_validation(self, payload):
        raw_bytes = payload if isinstance(payload, (bytes, bytearray)) else str(payload).encode()
        data = json.loads(raw_bytes.decode("utf-8"))
        header = data.get("header") or {}
        if header.get("event_type") == "im.message.receive_v1":
            try:
                self._on_message(data)
            except Exception:  # noqa: BLE001 - 单条事件失败不能拖垮长连接
                logger.exception("飞书消息事件处理异常")
        return None


def message_event_to_raw(data: dict) -> dict:
    """飞书 v2 事件 JSON -> Adapter 需要的扁平字段（与官方事件语义一致）。"""
    event = data.get("event") or {}
    message = event.get("message") or {}
    sender = event.get("sender") or {}
    sender_id = sender.get("sender_id") or {}
    return {
        "message_id": message.get("message_id"),
        "chat_id": message.get("chat_id"),
        "chat_type": message.get("chat_type"),
        "message_type": message.get("message_type"),
        "content": _clean_content(message.get("content")),
        "create_time": message.get("create_time"),
        "sender": {
            "sender_id": {
                "open_id": sender_id.get("open_id") or "",
                "user_id": sender_id.get("user_id") or "",
            }
        },
        "sender_name": "",
    }


def start_feishu_ws(app_id: str, app_secret: str, ingress) -> threading.Thread:
    _install_lightweight_lark()
    from lark_oapi.core.enum import LogLevel
    from lark_oapi.ws.client import Client

    handler = MinimalEventHandler(lambda data: ingress.handle("feishu", message_event_to_raw(data)))
    client = Client(app_id, app_secret, log_level=LogLevel.INFO, event_handler=handler)

    def run() -> None:
        try:
            client.start()
        except Exception:  # noqa: BLE001
            logger.exception("飞书长连接中断")

    thread = threading.Thread(target=run, daemon=True, name="feishu-ws")
    thread.start()
    logger.info("飞书长连接入口已启动（im.message.receive_v1）")
    return thread
