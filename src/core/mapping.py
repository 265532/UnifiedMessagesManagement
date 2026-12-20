"""平台无关双向转换：平台事件载荷 -> 统一消息 -> 出站发送载荷。

平台专有字段由 Adapter.normalize() 先归一化成通用键（event_id / conversation_id /
sender_id / text / message_type / occurred_at），核心不解析任何平台专有格式。
出站载荷也只是平台无关的中间结构，由 Adapter.build_send_payload() 再转成平台格式。
"""

from __future__ import annotations

import uuid
from typing import Any

from .schema import SCHEMA_VERSION, ValidationError, validate_message


class MappingError(ValueError):
    """载荷无法映射为符合契约的统一消息。"""


def to_unified(platform: str, raw: Any) -> dict:
    """把归一化后的平台事件载荷（或已归一化的统一消息）转成统一消息。"""
    if not isinstance(raw, dict):
        raise MappingError("平台载荷必须是对象")
    if "schema_version" in raw and "conversation" in raw:
        try:
            message = validate_message(raw)
        except ValidationError as exc:
            raise MappingError(str(exc)) from exc
        if message["platform"] != platform:
            raise MappingError("统一消息的 platform 与入口不一致")
        return message

    event_id = raw.get("event_id")
    conversation_id = raw.get("conversation_id")
    sender_id = raw.get("sender_id")
    if not event_id or not conversation_id or not sender_id:
        raise MappingError("载荷缺少 event_id / conversation_id / sender_id")
    content: dict = {"text": raw.get("text", "")}
    # PROD-15：入站附件声明（file_name / mime_type / size_bytes / platform_file_id /
    # checksum_sha256）原样带入统一消息的 content.attachments[]，不丢弃。
    if isinstance(raw.get("attachments"), list) and raw["attachments"]:
        content["attachments"] = raw["attachments"]
    message = {
        "schema_version": raw.get("schema_version", SCHEMA_VERSION),
        "message_id": None,
        "platform": platform,
        "platform_event_id": event_id,
        "platform_message_id": raw.get("platform_message_id"),
        "conversation": {
            "internal_conversation_id": None,
            "platform_conversation_id": conversation_id,
            "title": raw.get("conversation_title"),
            "conversation_type": raw.get("conversation_type", "direct"),
        },
        "sender": {
            "platform_user_id": sender_id,
            "display_name": raw.get("sender_name"),
        },
        "recipient": None,
        "message_type": raw.get("message_type", "text"),
        "content": content,
        "direction": "inbound",
        "status": "received",
        "reply_to": raw.get("reply_to"),
        "client_request_id": None,
        "occurred_at": raw.get("occurred_at", "2026-11-28T11:20:00+08:00"),
        "version": 0,
        "error": None,
    }
    try:
        validate_message(message)
    except ValidationError as exc:
        raise MappingError(str(exc)) from exc
    return message


def to_outbound(unified: dict) -> dict:
    """把统一消息转成平台无关的出站载荷；缺少 client_request_id 时补一个。"""
    message = validate_message(unified)
    conversation = message["conversation"]
    recipient = message.get("recipient") or message["sender"]
    return {
        "platform": message["platform"],
        "conversation_id": conversation["platform_conversation_id"],
        "recipient": recipient.get("platform_user_id"),
        "message_type": message["message_type"],
        "text": message["content"]["text"],
        "client_request_id": message.get("client_request_id") or f"req-{uuid.uuid4().hex}",
        "platform_event_id": message.get("platform_event_id"),
        "reply_to": message.get("reply_to"),
    }
