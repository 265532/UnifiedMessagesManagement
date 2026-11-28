"""统一消息运行时 Schema，对齐冻结契约 contracts/message.schema.json。

本模块只做标准库校验，不依赖任何平台 SDK；平台字段由 Adapter 归一化后传入。
"""

from __future__ import annotations

from typing import Any

SCHEMA_VERSION = "1.0.0"

SCHEMA_ENUMS = {
    "platform": ("feishu", "dingtalk"),
    "message_type": ("text", "file", "todo"),
    "direction": ("inbound", "outbound"),
    "status": (
        "received", "stored", "displayed", "processed", "replying", "replied",
        "confirmed", "parse_failed", "ignored", "send_failed", "dead",
    ),
    "conversation_type": ("direct", "group", "todo"),
}

REQUIRED_FIELDS = (
    "schema_version", "platform", "conversation", "sender", "message_type",
    "content", "direction", "status", "occurred_at", "version",
)

ALLOWED_FIELDS = frozenset({
    "schema_version", "message_id", "platform", "platform_event_id",
    "platform_message_id", "conversation", "sender", "recipient", "message_type",
    "content", "direction", "status", "reply_to", "client_request_id",
    "occurred_at", "version", "error",
})


class ValidationError(ValueError):
    """统一消息不符合冻结契约。"""


def validate_message(data: Any) -> dict:
    """校验并原样返回统一消息字典；任何不符合契约之处都抛 ValidationError。"""
    if not isinstance(data, dict):
        raise ValidationError("统一消息必须是对象")
    missing = [key for key in REQUIRED_FIELDS if key not in data]
    if missing:
        raise ValidationError(f"缺少必需字段: {', '.join(missing)}")
    extra = sorted(set(data) - ALLOWED_FIELDS)
    if extra:
        raise ValidationError(f"契约不允许的字段: {', '.join(extra)}")
    for key in ("platform", "message_type", "direction", "status"):
        if data[key] not in SCHEMA_ENUMS[key]:
            raise ValidationError(f"{key} 取值非法: {data[key]!r}")
    conversation = data["conversation"]
    if not isinstance(conversation, dict) or not conversation.get("platform_conversation_id"):
        raise ValidationError("conversation 缺少 platform_conversation_id")
    if conversation.get("conversation_type") not in SCHEMA_ENUMS["conversation_type"]:
        raise ValidationError("conversation_type 取值非法")
    sender = data["sender"]
    if not isinstance(sender, dict) or not sender.get("platform_user_id"):
        raise ValidationError("sender 缺少 platform_user_id")
    content = data["content"]
    if not isinstance(content, dict) or "text" not in content:
        raise ValidationError("content 缺少 text")
    if not isinstance(content["text"], str):
        raise ValidationError("content.text 必须是字符串")
    if not isinstance(data["version"], int) or data["version"] < 0:
        raise ValidationError("version 必须是非负整数")
    return data


class UnifiedMessage:
    """以字典为载体的轻量封装，便于与契约和数据库列直接对齐。"""

    def __init__(self, data: dict):
        self.data = validate_message(data)

    def to_dict(self) -> dict:
        return dict(self.data)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]


def sample_inbound(platform: str = "dingtalk", event_id: str = "evt-sample") -> dict:
    """构造符合契约的入站统一消息，供单测与验证器夹具使用（非真实平台事件）。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "message_id": None,
        "platform": platform,
        "platform_event_id": event_id,
        "platform_message_id": None,
        "conversation": {
            "internal_conversation_id": None,
            "platform_conversation_id": "cid-sample",
            "title": None,
            "conversation_type": "direct",
        },
        "sender": {"platform_user_id": "user-sample", "display_name": "Sample"},
        "recipient": None,
        "message_type": "text",
        "content": {"text": "sample message"},
        "direction": "inbound",
        "status": "received",
        "reply_to": None,
        "client_request_id": None,
        "occurred_at": "2026-11-28T11:20:00+08:00",
        "version": 0,
        "error": None,
    }
