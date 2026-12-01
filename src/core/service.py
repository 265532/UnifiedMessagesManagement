"""消息核心业务编排：接收、转换、去重、入库、路由、状态流转与回复受理。

本轮不做真实平台发送：回复只推进到 replying 并写入 outbox，真实发送与回执
由 Adapter 与 Outbox Worker（IM-03/IM-04 及后续任务）承担。
"""

from __future__ import annotations

from . import mapping, schema
from .router import MessageRouter, UnknownRoute
from .store import MessageStore

MAX_SEND_RETRIES = 5


class MessageService:
    def __init__(self, store: MessageStore, router: MessageRouter | None = None):
        self.store = store
        self.router = router or MessageRouter()

    def receive(self, platform: str, raw_payload: dict, adapter=None) -> dict:
        """接收平台事件：归一化 -> 映射 -> 校验 -> 幂等入库 -> 状态流转 -> 路由。"""
        try:
            payload = adapter.normalize(raw_payload) if adapter is not None else raw_payload
            message = mapping.to_unified(platform, payload)
        except (mapping.MappingError, schema.ValidationError) as exc:
            return {"result": "parse_failed", "status": "parse_failed", "error": str(exc)}
        result = self.store.insert_inbound(message)
        if not result["inserted"]:
            return {
                "result": "duplicate", "status": "ignored",
                "message_id": result["message_id"], "rejected_duplicates": 1,
            }
        message_id = result["message_id"]
        self.store.update_status(
            message_id, "received", "stored", 0, "ingest", "去重后入库"
        )
        try:
            self.router.route({
                "platform": platform,
                "message_type": message["message_type"],
                "message_id": message_id,
            })
            routed = True
        except UnknownRoute:
            routed = False
        return {
            "result": "accepted", "status": "stored",
            "message_id": message_id, "routed": routed,
        }

    def mark_displayed(self, message_id: int, expected_version: int) -> dict:
        return self.store.update_status(
            message_id, "stored", "displayed", expected_version, "web", "前端展示"
        )

    def mark_processed(self, message_id: int, expected_version: int) -> dict:
        return self.store.update_status(
            message_id, "displayed", "processed", expected_version, "user", "用户处理"
        )

    def reply(
        self, message_id: int, expected_version: int, text: str,
        client_request_id: str | None = None,
    ) -> dict:
        """受理回复：processed -> replying，并写入 outbox（不触发真实发送）。"""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("回复内容不能为空")
        message = self.store.update_status(
            message_id, "processed", "replying", expected_version, "user", "回复受理"
        )
        request_id = client_request_id or f"req-{message_id}-{message['version']}"
        outbound_source = dict(message)
        outbound_source["content"] = {"text": text}
        outbound_source["client_request_id"] = request_id
        outbound = mapping.to_outbound(outbound_source)
        outbox_id = self.store.add_outbox_event(message_id, request_id, outbound)
        return {
            "result": "accepted", "status": "replying",
            "message_id": message_id, "version": message["version"],
            "client_request_id": request_id, "outbox_id": outbox_id,
        }

    def mark_send_result(self, message_id: int, ok: bool, retries: int = 0) -> dict:
        """记录平台发送结果；失败可重试，重试耗尽转 dead。"""
        current = self.store.get_message(message_id)
        if ok:
            return self.store.update_status(
                message_id, "replying", "replied", current["version"], "worker", "平台发送成功"
            )
        failed = self.store.update_status(
            message_id, "replying", "send_failed", current["version"], "worker", "平台发送失败"
        )
        if retries >= MAX_SEND_RETRIES:
            return self.store.update_status(
                message_id, "send_failed", "dead", failed["version"], "worker", "重试耗尽"
            )
        return failed

    def retry_send(self, message_id: int) -> dict:
        current = self.store.get_message(message_id)
        return self.store.update_status(
            message_id, "send_failed", "replying", current["version"], "worker", "退避后重试"
        )

    def confirm(self, message_id: int) -> dict:
        current = self.store.get_message(message_id)
        return self.store.update_status(
            message_id, "replied", "confirmed", current["version"], "worker", "回执确认"
        )
