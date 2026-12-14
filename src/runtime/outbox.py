"""出站装配：受理回复 -> Adapter.build_send_payload -> Adapter.send -> 状态回流。

发送通道选择（平台差异只在这里做路由，不在核心与页面里判断）：
- 钉钉单聊：``robot_chat``（``robot/oToMessages/batchSend``），收件人用真实
  ``senderStaffId``；平台返回三个接收者列表，全部为空才算送达受理。
- 钉钉群：``session_webhook`` 原路回复（群内可见），平台返回 ``errcode=0``。
- 飞书：``reply``（``im/v1/messages/{message_id}/reply``）原路回复，返回
  ``code=0 / msg=success``。
"""

from __future__ import annotations

import logging

from .repo import RuntimeRepo, flatten

logger = logging.getLogger("runtime.outbox")


def receipt_key_from_result(platform: str, result: dict) -> str | None:
    """PROD-01：从发送响应提取回执查询键（钉钉 processQueryKey / 飞书出站 message_id）。"""
    if not result.get("ok"):
        return None
    response = result.get("response") or {}
    if platform == "dingtalk":
        return response.get("processQueryKey") or None
    if platform == "feishu":
        return (response.get("data") or {}).get("message_id") or None
    return None


def describe_dingtalk(result: dict) -> str:
    response = result.get("response") or {}
    if result.get("ok"):
        parts = [
            f"平台返回 errcode={response.get('errcode')}",
            f"http={response.get('http_status')}",
        ]
        for name in ("invalidStaffIdList", "filteredStaffIdList", "flowControlledStaffIdList"):
            if name in response:
                parts.append(f"{name}={response.get(name)}")
        if response.get("processQueryKey"):
            parts.append(f"processQueryKey={response['processQueryKey']}")
        return "；".join(parts)
    failures = result.get("failures") or [{}]
    last = failures[-1]
    return f"钉钉发送失败 errcode={result.get('errcode')} errmsg={last.get('errmsg')}"


def describe_feishu(result: dict) -> str:
    response = result.get("response") or {}
    if result.get("ok"):
        return (
            f"平台返回 code={response.get('code')}；msg={response.get('msg')}；"
            f"http={response.get('http_status')}；message_id={((response.get('data') or {}).get('message_id'))}"
        )
    failures = result.get("failures") or [{}]
    last = failures[-1]
    return f"飞书发送失败 code={result.get('code')} msg={last.get('msg')}"


class OutboxSender:
    def __init__(self, repo: RuntimeRepo, adapters: dict, hub, evidence=None):
        self.repo = repo
        self.adapters = adapters
        self.hub = hub
        self.evidence = evidence

    def _outbound(self, message: dict, context: dict, text: str, client_request_id: str) -> dict:
        platform = message["platform"]
        conversation_type = message["conversation"]["conversation_type"]
        if platform == "dingtalk":
            if conversation_type == "group":
                webhook = context.get("session_webhook")
                if not webhook:
                    raise ValueError("群会话缺少 sessionWebhook，无法原路回复")
                return {
                    "text": text,
                    "client_request_id": client_request_id,
                    "channel": "session_webhook",
                    "session_webhook": webhook,
                }
            staff_id = context.get("sender_staff_id")
            if not staff_id:
                raise ValueError("单聊缺少真实 senderStaffId，拒绝用加密 senderId 冒充收件人")
            return {
                "text": text,
                "client_request_id": client_request_id,
                "channel": "robot_chat",
                "recipient": staff_id,
            }
        if platform == "feishu":
            reply_to = context.get("platform_message_id") or message.get("platform_message_id")
            if not reply_to:
                raise ValueError("飞书回复缺少原消息 message_id")
            return {
                "text": text,
                "client_request_id": client_request_id,
                "channel": "reply",
                "reply_to": reply_to,
            }
        raise ValueError(f"不支持的平台: {platform}")

    def send(self, message_id: int) -> dict:
        try:
            message = self.repo.get_message(message_id)
        except KeyError:
            logger.error("发送失败：消息 %s 不存在", message_id)
            return {"ok": False, "error": "message_not_found"}
        adapter = self.adapters.get(message["platform"])
        if adapter is None:
            return self._fail(message_id, "未装配该平台 Adapter")
        context = self.repo.load_context(message_id)
        outbox = self.repo.latest_outbox(message_id) or {}
        # 回复正文以 outbox 受理的载荷为准；messages 表存的是原始入站文本。
        text = outbox.get("text") or message["content"]["text"]
        client_request_id = (
            outbox.get("client_request_id") or message.get("client_request_id")
            or f"msg-{message_id}"
        )
        outbox_id = outbox.get("outbox_id")
        try:
            outbound = self._outbound(message, context, text, client_request_id)
            media = outbox.get("media")
            if media is not None:
                outbound["media"] = media
            payload = adapter.build_send_payload(outbound)
        except Exception as exc:  # noqa: BLE001 - 载荷不合法必须失败可见
            logger.warning("出站载荷构造失败 message_id=%s: %s", message_id, exc)
            if outbox_id:
                self.repo.mark_outbox(outbox_id, "failed")
            return self._fail(message_id, f"{type(exc).__name__}: {exc}")

        if self.evidence:
            self.evidence.record("outbound_request", {
                "platform": message["platform"],
                "message_id": message_id,
                "channel": payload.get("channel"),
                "text": outbound["text"],
                "client_request_id": outbound["client_request_id"],
            })
        try:
            result = adapter.send(payload)
        except Exception as exc:  # noqa: BLE001 - 网络/鉴权异常记为发送失败
            logger.exception("平台发送异常 message_id=%s", message_id)
            return self._fail(message_id, f"{type(exc).__name__}: {exc}")

        ok = bool(result.get("ok"))
        if ok:
            try:
                receipt_key = receipt_key_from_result(message["platform"], result)
                if receipt_key:
                    self.repo.merge_content_json(message_id, {"receipt_key": receipt_key})
            except Exception:  # noqa: BLE001 - 留存失败不影响发送结果，查询通道降级
                logger.exception("receipt_key 留存失败 message_id=%s", message_id)
        if outbox_id:
            self.repo.mark_outbox(outbox_id, "sent" if ok else "failed")
        reason = (
            describe_dingtalk(result) if message["platform"] == "dingtalk" else describe_feishu(result)
        )
        if self.evidence:
            self.evidence.record("outbound_result", {
                "platform": message["platform"],
                "message_id": message_id,
                "ok": ok,
                "reason": reason,
                "platform_response": result.get("response") or result.get("failures"),
            })
        message_after = self.repo.finish_send(message_id, ok, reason)
        logger.info("发送结果 message_id=%s ok=%s %s", message_id, ok, reason)
        self.hub.broadcast({
            "type": "message.status_changed" if ok else "message.send_failed",
            "cursor": self.repo.cursor(),
            "data": {"message": message_after},
        })
        return {"ok": ok, "reason": reason}

    def _fail(self, message_id: int, reason: str) -> dict:
        try:
            pending = self.repo.latest_outbox(message_id)
            if pending:
                self.repo.mark_outbox(pending["outbox_id"], "failed")
        except Exception:  # noqa: BLE001
            logger.exception("标记 outbox 失败时出错 message_id=%s", message_id)
        try:
            message_after = self.repo.finish_send(message_id, False, reason)
        except Exception:  # noqa: BLE001 - 状态已变化时只记录，不重复推进
            logger.exception("记录发送失败时状态已变化 message_id=%s", message_id)
            return {"ok": False, "reason": reason}
        if self.evidence:
            self.evidence.record("outbound_result", {
                "message_id": message_id, "ok": False, "reason": reason,
            })
        self.hub.broadcast({
            "type": "message.send_failed",
            "cursor": self.repo.cursor(),
            "data": {"message": message_after},
        })
        return {"ok": False, "reason": reason}
