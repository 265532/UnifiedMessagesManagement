"""平台长连接入口：钉钉 Stream 与飞书 WebSocket 长连接。

只负责"收到事件 -> 交给 Ingress"，事件字段解析交给 ``connectors/*_adapter.py``。
两个连接都用官方 SDK；未安装 SDK 或凭证缺失时明确失败，不静默降级成轮询。
飞书端的轻量导入原因见 ``src/runtime/feishu_ws.py`` 顶部说明。
"""

from __future__ import annotations

import logging
import threading

logger = logging.getLogger("runtime.clients")


def start_dingtalk_stream(app_key: str, app_secret: str, ingress) -> threading.Thread:
    from dingtalk_stream import AckMessage, ChatbotHandler, Credential, DingTalkStreamClient
    from dingtalk_stream.chatbot import ChatbotMessage

    class LiveChatbotHandler(ChatbotHandler):
        async def process(self, callback):
            raw = dict(callback.data or {})
            logger.info("钉钉事件字段: %s", ",".join(sorted(raw)))
            try:
                ingress.handle("dingtalk", raw)
            except Exception:  # noqa: BLE001 - 事件处理异常必须记录且 ACK 避免重复投递
                logger.exception("钉钉事件处理异常")
            return AckMessage.STATUS_OK, "OK"

    client = DingTalkStreamClient(Credential(app_key, app_secret))
    client.register_callback_handler(ChatbotMessage.TOPIC, LiveChatbotHandler())

    def run() -> None:
        try:
            client.start_forever()
        except Exception:  # noqa: BLE001
            logger.exception("钉钉 Stream 连接中断")

    thread = threading.Thread(target=run, daemon=True, name="dingtalk-stream")
    thread.start()
    logger.info("钉钉 Stream 入口已启动（长连接）")
    return thread


def start_feishu_ws(app_id: str, app_secret: str, ingress) -> threading.Thread:
    from .feishu_ws import start_feishu_ws as _start

    return _start(app_id, app_secret, ingress)
