#!/usr/bin/env python3
"""IM-04 钉钉 Adapter —— 离线可测实现，不含真实平台调用。

边界（引用本文件时必须一并引用）：
- 本文件实现平台专有格式与统一消息之间的转换、回调加签校验、Token 缓存、
  发送载荷构造与发送编排；网络调用全部通过可注入的 transport 完成。
- 离线单测使用 Mock transport：Mock 通过不等于 M1/M2 通过，不等于真实
  测试企业收发成功，也不等于 IM-04 已验收。真实收发证据须由人工批准后
  在测试企业实际产生，并另行归档为 M2 manifest。
- 凭证只从环境变量或调用方注入的 credentials 读取；本文件与单测都不含
  任何真实 AppKey、口令、Webhook 地址或人员标识。
- 未配置凭证或 transport 时一律失败关闭，绝不伪造平台响应。

接口形态参考（仅形态与字段语义，来自 2026-11-30《钉钉 Stream 联调记录》）：
- 入站 Stream 回调：msgId（幂等键）、conversationType（1=单聊 / 2=群）、
  text.content、senderId（加密串，仅用于展示）、senderNick、
  conversationId、sessionWebhook（原路回复）、createAt（毫秒时间戳）。
- 出站：sessionWebhook 原路回复；群机器人 Webhook 需 HMAC-SHA256 加签与
  毫秒时间戳；机器人单聊接口的收件人必须用通讯录真实 userId，
  不能用回调里的加密 senderId。
- 成功判据：errcode=0。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import quote

from src.adapters.base import PlatformAdapter

# 只登记环境变量名，不写任何凭证值；运行时由 os.environ 或注入的 credentials 提供。
ENV_CLIENT_ID = "DINGTALK_APP_KEY"
ENV_SIGNING_KEY = "DINGTALK_WEBHOOK_SECRET"

SIGNATURE_SKEW_MS = 300_000
TOKEN_REFRESH_SKEW_SECONDS = 60
DIRECT = "direct"
GROUP = "group"


class AdapterError(ValueError):
    """钉钉载荷或配置不符合契约。"""


class CredentialsMissing(AdapterError):
    """未配置凭证或 transport，失败关闭。"""


class PlatformRejected(AdapterError):
    """平台返回非成功码或响应不合法。"""


def sign_webhook(secret: str, timestamp_ms: str) -> str:
    """群机器人加签：base64(HMAC-SHA256(secret, timestamp + 换行 + secret))。

    钉钉加签只使用时间戳与密钥，不含请求正文；body 参数在 verify_signature
    中保留仅为满足统一 Adapter 接口。
    """
    message = f"{timestamp_ms}\n{secret}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


class TokenCache:
    """Token 缓存：提前刷新；刷新失败不沿用旧值。"""

    def __init__(
        self,
        provider: Callable[[], dict],
        clock: Callable[[], float] | None = None,
        skew_seconds: int = TOKEN_REFRESH_SKEW_SECONDS,
    ):
        self._provider = provider
        self._clock = clock or time.time
        self._skew = skew_seconds
        self._value = ""
        self._expires_at = 0.0

    def get(self) -> str:
        now = self._clock()
        if self._value and now < self._expires_at - self._skew:
            return self._value
        result = self._provider()
        if not isinstance(result, dict) or not result.get("token"):
            raise PlatformRejected("token 响应缺少 token 字段")
        try:
            ttl = float(result.get("expires_in", 7200))
        except (TypeError, ValueError) as exc:
            raise PlatformRejected("expires_in 非法") from exc
        if ttl <= 0:
            raise PlatformRejected("expires_in 必须为正数")
        self._value = str(result["token"])
        self._expires_at = now + ttl
        return self._value


class DingTalkAdapter(PlatformAdapter):
    """钉钉 Adapter：复用统一接口，把平台差异全部封装在此。"""

    platform = "dingtalk"

    def __init__(
        self,
        credentials: dict | None = None,
        transport: Callable[[dict], dict] | None = None,
        token_provider: Callable[[], dict] | None = None,
        clock: Callable[[], float] | None = None,
        max_attempts: int = 3,
    ):
        self._credentials = dict(credentials) if credentials is not None else None
        self._transport = transport
        self._clock = clock or time.time
        self._max_attempts = max(1, int(max_attempts))
        self._tokens = TokenCache(token_provider or self._default_token_provider, clock=clock)

    def _config(self, key: str, env_name: str) -> str:
        if self._credentials is not None:
            return str(self._credentials.get(key) or "")
        return os.environ.get(env_name, "")

    def _default_token_provider(self) -> dict:
        # 真实换 token 是平台网络调用；离线路径不发起，明确失败关闭。
        raise CredentialsMissing("未注入 token_provider；真实 token 获取需人工批准与测试企业凭证")

    def get_access_token(self) -> str:
        """供外部编排使用；离线未注入 provider 时抛 CredentialsMissing。"""
        return self._tokens.get()

    def normalize(self, raw_payload: dict) -> dict:
        """把钉钉事件归一化成 core.mapping.to_unified 需要的通用键。"""
        if not isinstance(raw_payload, dict):
            raise AdapterError("钉钉事件载荷必须是对象")
        event_id = raw_payload.get("msgId") or raw_payload.get("eventId")
        if not event_id:
            raise AdapterError("缺少 msgId，无法作为 platform_event_id 幂等键")
        text = ""
        content = raw_payload.get("text")
        if isinstance(content, dict):
            text = str(content.get("content") or "")
        elif isinstance(content, str):
            text = content
        if not text.strip():
            raise AdapterError("消息文本为空，无法归一化")
        sender_id = raw_payload.get("senderId")
        if not sender_id:
            raise AdapterError("缺少 senderId，无法标识发送方")
        conversation_id = (
            raw_payload.get("conversationId")
            or raw_payload.get("sessionWebhook")
            or event_id
        )
        conversation_type = (
            GROUP if str(raw_payload.get("conversationType")) in {"2", "group"} else DIRECT
        )
        return {
            "event_id": str(event_id),
            "conversation_id": str(conversation_id),
            "conversation_type": conversation_type,
            "conversation_title": raw_payload.get("conversationTitle") or raw_payload.get("senderNick"),
            "sender_id": str(sender_id),
            "sender_name": raw_payload.get("senderNick"),
            "text": text,
            "message_type": "text",
            "occurred_at": self._occurred_at(raw_payload),
            "platform_message_id": str(event_id),
            "session_webhook": raw_payload.get("sessionWebhook"),
            "reply_to": raw_payload.get("reply_to"),
        }

    @staticmethod
    def _occurred_at(raw_payload: dict) -> str:
        raw = raw_payload.get("createAt") or raw_payload.get("timestamp")
        if raw is None:
            raise AdapterError("缺少 createAt，拒绝编造事件时间")
        try:
            millis = int(raw)
        except (TypeError, ValueError) as exc:
            raise AdapterError("createAt 不是毫秒时间戳") from exc
        if millis <= 0:
            raise AdapterError("createAt 非法")
        return datetime.fromtimestamp(millis / 1000, tz=timezone.utc).isoformat()

    def build_send_payload(self, outbound: dict) -> dict:
        """把平台无关出站载荷转换成钉钉请求体；不发起网络调用。"""
        if not isinstance(outbound, dict):
            raise AdapterError("出站载荷必须是对象")
        text = outbound.get("text")
        if not isinstance(text, str) or not text.strip():
            raise AdapterError("出站文本不能为空")
        request_id = outbound.get("client_request_id")
        if not request_id:
            raise AdapterError("缺少 client_request_id，无法保证幂等")
        channel = outbound.get("channel") or (
            "session_webhook" if outbound.get("session_webhook") else "webhook"
        )
        payload: dict[str, Any] = {
            "channel": channel,
            "client_request_id": str(request_id),
            "body": {"msgtype": "text", "text": {"content": text}},
        }
        if channel == "session_webhook":
            url = outbound.get("session_webhook")
            if not url:
                raise AdapterError("session_webhook 通道缺少原路回复地址")
            payload["url"] = url
        elif channel == "robot_chat":
            recipient = outbound.get("recipient")
            if not recipient:
                raise AdapterError("robot_chat 通道缺少真实 userId 收件人")
            robot_code = self._config("client_id", ENV_CLIENT_ID)
            if not robot_code:
                raise CredentialsMissing("robot_chat 通道缺少 robotCode 配置，失败关闭")
            payload["body"] = {
                "robotCode": robot_code,
                "userIds": [str(recipient)],
                "msgKey": "sampleText",
                "msgParam": json.dumps({"content": text}, ensure_ascii=False),
            }
        elif channel == "webhook":
            signing_key = self._config("signing_key", ENV_SIGNING_KEY)
            if not signing_key:
                raise CredentialsMissing("webhook 通道缺少加签密钥，失败关闭")
            timestamp_ms = str(int(self._clock() * 1000))
            payload["timestamp"] = timestamp_ms
            payload["sign"] = sign_webhook(signing_key, timestamp_ms)
            payload["sign_urlencoded"] = quote(payload["sign"], safe="")
        else:
            raise AdapterError(f"未知发送通道: {channel}")
        return payload

    def verify_signature(self, headers: dict, body: bytes) -> bool:
        """校验回调加签；缺密钥、缺签名、时间戳越界一律失败关闭。"""
        if not isinstance(headers, dict) or not isinstance(body, (bytes, bytearray)):
            return False
        signing_key = self._config("signing_key", ENV_SIGNING_KEY)
        if not signing_key:
            return False
        timestamp = str(headers.get("timestamp") or headers.get("Timestamp") or "")
        incoming = str(headers.get("sign") or headers.get("Sign") or "")
        if not timestamp.isdigit() or not incoming:
            return False
        if abs(int(self._clock() * 1000) - int(timestamp)) > SIGNATURE_SKEW_MS:
            return False
        expected = sign_webhook(signing_key, timestamp)
        return hmac.compare_digest(expected, incoming) or hmac.compare_digest(
            quote(expected, safe=""), incoming
        )

    def send(self, payload: dict) -> dict:
        """执行发送编排；真实网络调用必须由注入的 transport 完成。"""
        if not isinstance(payload, dict) or not isinstance(payload.get("body"), dict):
            raise AdapterError("发送载荷非法，缺少 body")
        if not payload.get("client_request_id"):
            raise AdapterError("缺少 client_request_id，拒绝非幂等发送")
        if self._transport is None:
            raise CredentialsMissing("未注入 transport；真实发送需人工批准与测试企业凭证")
        failures: list[dict] = []
        for attempt in range(1, self._max_attempts + 1):
            response = self._transport(payload)
            if not isinstance(response, dict):
                raise PlatformRejected("平台响应不是对象")
            if response.get("errcode") == 0:
                return {
                    "ok": True,
                    "errcode": 0,
                    "attempts": attempt,
                    "client_request_id": payload["client_request_id"],
                    "response": response,
                }
            failures.append({
                "attempt": attempt,
                "errcode": response.get("errcode"),
                "errmsg": response.get("errmsg"),
            })
        return {
            "ok": False,
            "errcode": failures[-1]["errcode"] if failures else None,
            "attempts": self._max_attempts,
            "client_request_id": payload["client_request_id"],
            "failures": failures,
        }
