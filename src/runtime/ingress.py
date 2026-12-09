"""入站装配：平台 Stream 事件 -> connectors/ Adapter.normalize -> 核心 receive。

只做编排与上下文保存；字段解析、缺字段拒绝、幂等键选择全部在 Adapter 与
``src/core`` 内完成，本文件不重复实现平台格式判断。
"""

from __future__ import annotations

import logging

from .repo import RuntimeRepo, flatten

logger = logging.getLogger("runtime.ingress")


def extract_reply_context(platform: str, raw: dict) -> dict:
    """提取"回到原会话"所需的最小上下文；不含文本与昵称以外的人员信息。"""
    if platform == "dingtalk":
        return {
            "sender_staff_id": raw.get("senderStaffId") or "",
            "session_webhook": raw.get("sessionWebhook") or "",
            "open_conversation_id": raw.get("conversationId") or "",
            "conversation_type": "group" if str(raw.get("conversationType")) == "2" else "direct",
            "platform_message_id": raw.get("msgId") or "",
            "robot_code": raw.get("robotCode") or "",
        }
    if platform == "feishu":
        message = raw.get("message") if isinstance(raw.get("message"), dict) else raw
        return {
            "chat_id": message.get("chat_id") or "",
            "chat_type": message.get("chat_type") or "",
            "platform_message_id": message.get("message_id") or "",
            "conversation_type": "group" if message.get("chat_type") == "group" else "direct",
        }
    return {}


class Ingress:
    def __init__(self, repo: RuntimeRepo, hub, adapters: dict, evidence=None):
        self.repo = repo
        self.hub = hub
        self.adapters = adapters
        self.evidence = evidence

    def handle(self, platform: str, raw: dict, trigger_text: str | None = None) -> dict:
        adapter = self.adapters.get(platform)
        if adapter is None:
            logger.error("平台 %s 未装配 Adapter，拒绝处理", platform)
            return {"result": "adapter_missing"}
        try:
            result = self.repo.receive(platform, raw, adapter)
        except ValueError as exc:
            # Adapter 的格式/缺字段拒绝：按契约的 parse_failed 语义返回，不落库
            # （缺 platform_event_id 时无法生成幂等键，编造 id 会污染去重约束）。
            logger.warning("入站解析失败: %s", exc)
            if self.evidence:
                self.evidence.record(
                    "inbound_parse_failed",
                    {"platform": platform, "error": str(exc)[:300]},
                )
            return {"result": "parse_failed", "status": "parse_failed", "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - 入口异常必须可见，不静默
            logger.exception("入站处理异常: %s", type(exc).__name__)
            if self.evidence:
                self.evidence.record(
                    "inbound_error",
                    {"platform": platform, "error_type": type(exc).__name__, "error": str(exc)[:300]},
                )
            return {"result": "error", "error": str(exc)}

        if result.get("result") == "accepted":
            message_id = result["message_id"]
            context = extract_reply_context(platform, raw)
            self.repo.save_context(message_id, platform, context)
            message = self.repo.get_message(message_id)
            logger.info(
                "入站已入库 platform=%s message_id=%s type=%s",
                platform, message_id, message.get("conversation", {}).get("conversation_type"),
            )
            if self.evidence:
                self.evidence.record(
                    "inbound_accepted",
                    {
                        "platform": platform,
                        "message_id": message_id,
                        "platform_event_id_sha256": self.evidence.hash(
                            message.get("platform_event_id") or ""
                        ),
                        "conversation_type": message["conversation"]["conversation_type"],
                        "text": message["content"]["text"],
                        "sender_name_present": bool((message.get("sender") or {}).get("display_name")),
                    },
                )
            self.hub.broadcast({
                "type": "message.created",
                "cursor": self.repo.cursor(),
                "data": {"message": flatten(message)},
            })
        elif result.get("result") == "duplicate":
            # NFR-03：同一平台事件重放时，核心层按 uk_inbound_event 判定为 duplicate。
            # 入口不重复入库、不广播，只记录并原样返回，供 Webhook 层回 409。
            logger.info("入站重复事件已去重 platform=%s", platform)
            if self.evidence:
                self.evidence.record("inbound_duplicate", {"platform": platform})
        else:
            logger.info("入站未入库 result=%s detail=%s", result.get("result"), result.get("status"))
        return result
